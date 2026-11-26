"""Payment tools: Razorpay Payment Links when keys are set, a local stub otherwise.

Set RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET (test-mode keys start with rzp_test_) to
create real links. Idempotency is end to end: our key becomes Razorpay's
`reference_id`, which Razorpay refuses to reuse, so a retried tool call or a
reconnected call can never create a second link for the same request.
"""

from __future__ import annotations

import hashlib
import logging
import os
import time
from datetime import datetime
from typing import Any

import aiohttp

from services.pii import mask_text

logger = logging.getLogger(__name__)

RAZORPAY_URL = "https://api.razorpay.com/v1/payment_links"

# Same contract for the stub: a repeated key returns the first result.
_seen: dict[str, dict] = {}


def reference_id(idempotency_key: str) -> str:
    """Razorpay allows 40 characters; our key (room + action + values) is longer."""
    return "yaprr_" + hashlib.sha256(idempotency_key.encode()).hexdigest()[:30]


def link_payload(customer_name: str, amount_rupees: int, contact: str, idempotency_key: str,
                 notes: dict[str, str] | None = None) -> dict[str, Any]:
    digits = "".join(ch for ch in contact if ch.isdigit())[-10:]
    payload: dict[str, Any] = {
        "amount": int(amount_rupees) * 100,  # paise
        "currency": "INR",
        "description": f"EMI payment for {customer_name}",
        "reference_id": reference_id(idempotency_key),
        "expire_by": int(time.time()) + 3 * 24 * 3600,
        "customer": {"name": customer_name, **({"contact": "+91" + digits} if len(digits) == 10 else {})},
        "notify": {"sms": len(digits) == 10, "email": False},
        "notes": notes or {},
    }
    return payload


async def create_payment_request(customer_name: str, amount: int, send_to_number: str = "",
                                 idempotency_key: str = "", default_contact: str = "") -> dict:
    if idempotency_key and idempotency_key in _seen:
        return _seen[idempotency_key]
    contact = send_to_number or default_contact
    key_id, secret = os.getenv("RAZORPAY_KEY_ID", ""), os.getenv("RAZORPAY_KEY_SECRET", "")
    if key_id and secret:
        result = await _razorpay_link(customer_name, amount, contact, idempotency_key, key_id, secret)
    else:
        logger.info("[payment] stub link | %s | ₹%s | to=%s", customer_name, amount, mask_text(contact) or "none")
        result = {"status": "created", "provider": "stub", "amount": amount, "sms_sent": False,
                  "short_url": f"https://pay.example.com/stub/{reference_id(idempotency_key or customer_name)}",
                  "created_at": datetime.now().isoformat()}
    result["idempotency_key"] = idempotency_key
    if idempotency_key and result.get("status") != "error":
        _seen[idempotency_key] = result
    return result


async def _razorpay_link(customer_name: str, amount: int, contact: str, idem: str, key_id: str, secret: str) -> dict:
    payload = link_payload(customer_name, amount, contact, idem or f"{customer_name}-{time.time()}")
    auth = aiohttp.BasicAuth(key_id, secret)
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=8)) as http:
            async with http.post(RAZORPAY_URL, json=payload, auth=auth) as r:
                body = await r.json(content_type=None)
            if r.status == 400 and "reference" in str(body).lower():
                # This exact link was already created (e.g. the worker restarted mid-call): return it, don't make a 2nd.
                async with http.get(RAZORPAY_URL, params={"reference_id": payload["reference_id"]}, auth=auth) as g:
                    found = ((await g.json(content_type=None)) or {}).get("payment_links") or [{}]
                return {"status": found[0].get("status", "created"), "provider": "razorpay", "duplicate": True,
                        "link_id": found[0].get("id"), "short_url": found[0].get("short_url"), "amount": amount,
                        "sms_sent": payload["notify"]["sms"]}
        if r.status >= 300:
            logger.warning("[payment] razorpay %s: %s", r.status, body)
            return {"status": "error", "provider": "razorpay", "http_status": r.status,
                    "error": (body.get("error") or {}).get("description", str(body))[:200]}
        logger.info("[payment] razorpay link %s | ₹%s | sms=%s", body.get("id"), amount, payload["notify"]["sms"])
        return {"status": body.get("status", "created"), "provider": "razorpay", "link_id": body.get("id"),
                "short_url": body.get("short_url"), "amount": amount, "sms_sent": payload["notify"]["sms"]}
    except Exception as exc:  # noqa: BLE001 - the call goes on; the agent is told it failed
        logger.warning("[payment] razorpay request failed: %s", exc)
        return {"status": "error", "provider": "razorpay", "error": str(exc)[:200]}


async def log_payment_promise(customer_name: str, promised_date: str, amount: int, reason: str = "",
                              idempotency_key: str = "") -> dict:
    logger.info("[payment] promise | %s | %s | ₹%s | %s", customer_name, promised_date, amount, reason)
    return {"status": "promise_logged", "customer_name": customer_name, "promised_date": promised_date,
            "amount": amount, "reason": reason, "idempotency_key": idempotency_key}

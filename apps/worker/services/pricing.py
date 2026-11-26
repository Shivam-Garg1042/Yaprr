"""Per-model LLM prices, so the cost estimate follows whichever model an agent uses.

USD per 1M tokens (input, output). Public list prices, checked 2026-11-05;
update when providers change them. Models not listed fall back to the
PRICE_LLM_* env values in services/config.py.
"""

from __future__ import annotations

import dataclasses

from services.config import AppConfig, Pricing

LLM_PRICES_USD_PER_M: dict[str, tuple[float, float]] = {
    "qwen/qwen3.8-27b": (0.80, 4.00),  # Groq
    "gemini-2.5-flash": (0.30, 2.50),
    "gpt-4.1-mini": (0.40, 1.60),  # OpenAI, checked 2026-11-16
    "gpt-4.1-nano": (0.10, 0.40),
}


# TTS, USD per 1M characters.
TTS_PRICES_USD_PER_M_CHARS: dict[str, float] = {
    "cartesia": 45.0,           # credit-based plans; ~$45-50 per 1M chars on the paid tiers
    "sarvam": 3000 / 88,        # Bulbul v3: Rs 3 per 1,000 chars pay-as-you-go (sarvam.ai/api-pricing, 2026-11)
}


def pricing_for(config: AppConfig) -> Pricing:
    p = config.pricing
    tts = TTS_PRICES_USD_PER_M_CHARS.get(config.tts_provider)
    if tts is not None:
        p = dataclasses.replace(p, tts_usd_per_m_chars=tts)
    prices = LLM_PRICES_USD_PER_M.get(config.llm_model)
    if prices:
        p = dataclasses.replace(p, llm_usd_per_m_input=prices[0], llm_usd_per_m_output=prices[1])
    return p

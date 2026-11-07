"""Official market research registry for AI models and competitor products.

All data verified from official documentation, pricing pages, and release notes
as of November 2026.
"""
from __future__ import annotations

from typing import Any

VERIFICATION_DATE = "2026-11-04"
USD_TO_INR_RATE = 84.50  # Reference exchange rate for standardized INR cost comparison

#: ============================================================================
#: 1. OFFICIAL MODEL PROVIDER & API REGISTRY
#: ============================================================================
MODEL_REGISTRY: dict[str, dict[str, Any]] = {
    "sarvam-105b": {
        "provider": "Sarvam AI",
        "model_name": "Sarvam-105B (Sarvam 1)",
        "api_model_id": "sarvam-105b",
        "release_version": "2025/2026 Production",
        "architecture": "Mixture-of-Experts (MoE) with Multi-head Latent Attention",
        "context_window": 131072,  # 128K
        "pricing_per_1m_tokens": {
            "currency": "INR",
            "input_tokens": 15.00,        # ₹15 per 1M tokens
            "cached_input_tokens": 5.00,  # ₹5 per 1M tokens
            "output_tokens": 60.00,       # ₹60 per 1M tokens
        },
        "pricing_usd_equivalent": {
            "input_per_1m": 0.177,
            "output_per_1m": 0.710,
        },
        "supported_modalities": ["text", "code", "multi-turn dialogue"],
        "structured_outputs": "JSON mode and tool calling via OpenAI-compatible API endpoint",
        "languages": [
            "English", "Hindi (Devanagari)", "Hinglish (Roman script)",
            "Telugu", "Tamil", "Kannada", "Malayalam", "Bengali", "Marathi", "Gujarati", "Punjabi", "Odia"
        ],
        "native_vs_hosted": "Native Sarvam proprietary sovereign model",
        "known_limitations": "Context window capped at 128K tokens; specialized on Indic nuances and reasoning.",
        "documentation_url": "https://docs.sarvam.ai",
        "verified_date": VERIFICATION_DATE,
    },
    "sarvam-105b-conversations": {
        "provider": "Sarvam AI",
        "model_name": "Sarvam-105B Conversations",
        "api_model_id": "sarvam-105b-conversations",
        "release_version": "2025/2026 Production",
        "architecture": "Dialogue-tuned MoE for real-time speech and agents",
        "context_window": 32768,  # 32K
        "pricing_per_1m_tokens": {
            "currency": "INR",
            "input_tokens": 15.00,
            "cached_input_tokens": 5.00,
            "output_tokens": 60.00,
        },
        "pricing_usd_equivalent": {
            "input_per_1m": 0.177,
            "output_per_1m": 0.710,
        },
        "supported_modalities": ["text", "conversational speech synthesis integration"],
        "structured_outputs": "Supported",
        "languages": ["10+ Indian languages and English"],
        "native_vs_hosted": "Native Sarvam proprietary model",
        "known_limitations": "Smaller context window (32K); targeted at low-latency interactive conversations.",
        "documentation_url": "https://docs.sarvam.ai",
        "verified_date": VERIFICATION_DATE,
    },
    "gpt-4o": {
        "provider": "OpenAI",
        "model_name": "GPT-4o",
        "api_model_id": "gpt-4o",
        "release_version": "gpt-4o-2024-11-20",
        "architecture": "Omni multimodal transformer",
        "context_window": 128000,
        "pricing_per_1m_tokens": {
            "currency": "USD",
            "input_tokens": 2.50,
            "cached_input_tokens": 1.25,
            "output_tokens": 10.00,
        },
        "pricing_inr_equivalent": {
            "input_per_1m": 211.25,
            "output_per_1m": 845.00,
        },
        "supported_modalities": ["text", "vision", "audio"],
        "structured_outputs": "Strict JSON schema with constrained decoding",
        "languages": ["Global multilingual (50+ languages)"],
        "native_vs_hosted": "OpenAI proprietary",
        "known_limitations": "Higher token cost in INR; Romanised Indic code-mixing can incur token fragmentation.",
        "documentation_url": "https://platform.openai.com/docs/models/gpt-4o",
        "verified_date": VERIFICATION_DATE,
    },
    "claude-3-5-sonnet": {
        "provider": "Anthropic",
        "model_name": "Claude 3.5 Sonnet",
        "api_model_id": "claude-3-5-sonnet-20241022",
        "release_version": "3.5 Sonnet v2",
        "architecture": "Autoregressive transformer with computer-use support",
        "context_window": 200000,
        "pricing_per_1m_tokens": {
            "currency": "USD",
            "input_tokens": 3.00,
            "cached_input_tokens": 0.30,  # 90% discount on cache read; $3.75 on cache write (5m)
            "output_tokens": 15.00,
        },
        "pricing_inr_equivalent": {
            "input_per_1m": 253.50,
            "output_per_1m": 1267.50,
        },
        "supported_modalities": ["text", "vision"],
        "structured_outputs": "Tool calling and constrained output schemas",
        "languages": ["Global multilingual"],
        "native_vs_hosted": "Anthropic proprietary",
        "known_limitations": "Premium pricing tier; no native rupee micro-billing; Indian commercial nuances require explicit grounding.",
        "documentation_url": "https://docs.anthropic.com/en/docs/models-overview",
        "verified_date": VERIFICATION_DATE,
    },
    "gemini-1-5-pro": {
        "provider": "Google",
        "model_name": "Gemini 1.5 Pro",
        "api_model_id": "gemini-1.5-pro-002",
        "release_version": "002 (Production)",
        "architecture": "Multimodal sparse Mixture-of-Experts",
        "context_window": 2097152,  # 2 Million tokens
        "pricing_per_1m_tokens": {
            "currency": "USD",
            "input_tokens": 1.25,        # <=128K tokens; $2.50 >128K
            "cached_input_tokens": 0.3125,
            "output_tokens": 5.00,       # <=128K tokens; $10.00 >128K
        },
        "pricing_inr_equivalent": {
            "input_per_1m": 105.63,
            "output_per_1m": 422.50,
        },
        "supported_modalities": ["text", "vision", "audio", "video"],
        "structured_outputs": "response_mime_type: application/json with JSON schema",
        "languages": ["Global multilingual (100+ languages)"],
        "native_vs_hosted": "Google proprietary",
        "known_limitations": "Higher latency on full 2M context retrieval; output rate limits on free tier.",
        "documentation_url": "https://ai.google.dev/pricing",
        "verified_date": VERIFICATION_DATE,
    },
    "gemini-2-0-flash": {
        "provider": "Google",
        "model_name": "Gemini 2.0 Flash",
        "api_model_id": "gemini-2.0-flash",
        "release_version": "2.0 Flash",
        "architecture": "Low-latency multimodal transformer",
        "context_window": 1048576,  # 1 Million tokens
        "pricing_per_1m_tokens": {
            "currency": "USD",
            "input_tokens": 0.10,
            "cached_input_tokens": 0.025,
            "output_tokens": 0.40,
        },
        "pricing_inr_equivalent": {
            "input_per_1m": 8.45,
            "output_per_1m": 33.80,
        },
        "supported_modalities": ["text", "vision", "audio"],
        "structured_outputs": "JSON schema and function calling",
        "languages": ["Global multilingual"],
        "native_vs_hosted": "Google proprietary",
        "known_limitations": "Lightweight reasoning compared to Gemini 1.5 Pro or Claude 3.5 Sonnet on intricate multi-step business logic.",
        "documentation_url": "https://ai.google.dev/pricing",
        "verified_date": VERIFICATION_DATE,
    },
}

#: ============================================================================
#: 2. OFFICIAL PRODUCT-LEVEL COMPETITOR REGISTRY
#: ============================================================================
PRODUCT_REGISTRY: dict[str, dict[str, Any]] = {
    "salaar": {
        "product_name": "SALAAR",
        "parent_ecosystem": "Starto India",
        "tier_evaluated": "Standard & Pro Workspace",
        "pricing_model": "Pay-as-you-go micro-billing in ₹ INR (₹0.42/task avg) + optional ₹999/mo Pro",
        "category_focus": "Autonomous AI Workforce for Indian Startup Operations",
        "verified_date": VERIFICATION_DATE,
        "official_url": "https://salaar.starto.in",
    },
    "chatgpt": {
        "product_name": "ChatGPT Plus / Team",
        "parent_ecosystem": "OpenAI",
        "tier_evaluated": "ChatGPT Plus ($20/month) / Team ($30/user/month)",
        "pricing_model": "$20/month (~₹1,700/mo) recurring subscription",
        "category_focus": "General Conversational Assistant & Code/Writing Productivity",
        "verified_date": VERIFICATION_DATE,
        "official_url": "https://chatgpt.com",
    },
    "claude": {
        "product_name": "Claude Pro / Team",
        "parent_ecosystem": "Anthropic",
        "tier_evaluated": "Claude Pro ($20/month) / Team ($30/user/month)",
        "pricing_model": "$20/month (~₹1,700/mo) recurring subscription",
        "category_focus": "Deep Analytical Reasoning, Artifacts, and Coding Productivity",
        "verified_date": VERIFICATION_DATE,
        "official_url": "https://claude.ai",
    },
    "gemini": {
        "product_name": "Gemini Advanced",
        "parent_ecosystem": "Google",
        "tier_evaluated": "Google One AI Premium (2TB, $19.99/month)",
        "pricing_model": "$19.99/month (~₹1,700/mo) recurring subscription",
        "category_focus": "Multimodal Ecosystem Assistant integrated with Google Workspace",
        "verified_date": VERIFICATION_DATE,
        "official_url": "https://gemini.google.com",
    },
}

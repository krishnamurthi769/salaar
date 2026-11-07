"""Provider Capability Registry.

Maintains formal capability specifications for all registered LLM providers and models:
context limits, supported modalities, tool-calling, streaming, languages, and pricing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Modality(str, Enum):
    TEXT = "text"
    AUDIO = "audio"
    IMAGE = "image"
    EMBEDDING = "embedding"


class CapabilityService(str, Enum):
    CHAT = "chat"
    TRANSLATION = "translation"
    SPEECH_TO_TEXT = "speech_to_text"
    TEXT_TO_SPEECH = "text_to_speech"
    DOCUMENT_INTELLIGENCE = "document_intelligence"


@dataclass
class ModelCapability:
    provider: str
    model: str
    services: list[CapabilityService] = field(default_factory=list)
    modalities: list[Modality] = field(default_factory=lambda: [Modality.TEXT])
    context_window: int = 8192
    supports_streaming: bool = True
    supports_tools: bool = True
    supports_structured_output: bool = True
    cost_per_1k_input_inr: float = 0.0
    cost_per_1k_cached_input_inr: float = 0.0
    cost_per_1k_output_inr: float = 0.0
    supported_languages: list[str] = field(default_factory=lambda: ["en-IN"])
    timeout_seconds: float = 30.0
    max_retries: int = 3
    effective_date: str = "2026-04-01"
    verified_at: str = "2026-11-05T00:00:00Z"
    source_url: str = "https://www.sarvam.ai/pricing"


REGISTRY: dict[str, ModelCapability] = {
    # Sarvam AI Indic Flagship & Specialized Services
    "sarvam/sarvam-105b": ModelCapability(
        provider="sarvam",
        model="sarvam-105b",
        services=[CapabilityService.CHAT],
        modalities=[Modality.TEXT],
        context_window=131072,  # 128K context
        supports_streaming=True,
        supports_tools=True,
        supports_structured_output=True,
        cost_per_1k_input_inr=0.015,
        cost_per_1k_cached_input_inr=0.005,
        cost_per_1k_output_inr=0.060,
        supported_languages=[
            "en-IN", "hi-IN", "hi-Latn", "te-IN", "ta-IN", "kn-IN", "mr-IN",
            "bn-IN", "gu-IN", "ml-IN", "pa-IN", "or-IN",
        ],
    ),
    "sarvam/sarvam-2b": ModelCapability(
        provider="sarvam",
        model="sarvam-2b",
        services=[CapabilityService.CHAT],
        modalities=[Modality.TEXT],
        context_window=8192,
        supports_streaming=True,
        supports_tools=False,
        supports_structured_output=True,
        cost_per_1k_input_inr=0.04,
        cost_per_1k_output_inr=0.08,
        supported_languages=[
            "en-IN", "hi-IN", "hi-Latn", "te-IN", "ta-IN", "kn-IN", "mr-IN",
            "bn-IN", "gu-IN", "ml-IN", "pa-IN", "or-IN",
        ],
    ),
    "sarvam/mayura:v1": ModelCapability(
        provider="sarvam",
        model="mayura:v1",
        services=[CapabilityService.TRANSLATION],
        modalities=[Modality.TEXT],
        context_window=4096,
        supports_streaming=False,
        supports_tools=False,
        supports_structured_output=False,
        cost_per_1k_input_inr=0.10,
        cost_per_1k_output_inr=0.10,
        supported_languages=[
            "en-IN", "hi-IN", "hi-Latn", "te-IN", "ta-IN", "kn-IN", "mr-IN",
            "bn-IN", "gu-IN", "ml-IN", "pa-IN", "or-IN",
        ],
    ),
    "sarvam/saaras:v1": ModelCapability(
        provider="sarvam",
        model="saaras:v1",
        services=[CapabilityService.SPEECH_TO_TEXT],
        modalities=[Modality.AUDIO, Modality.TEXT],
        context_window=0,
        supports_streaming=False,
        supports_tools=False,
        supports_structured_output=False,
        cost_per_1k_input_inr=0.50,  # ~ ₹0.50 per minute
        supported_languages=["hi-IN", "te-IN", "ta-IN", "kn-IN", "mr-IN", "en-IN"],
    ),
    "sarvam/bulbul:v1": ModelCapability(
        provider="sarvam",
        model="bulbul:v1",
        services=[CapabilityService.TEXT_TO_SPEECH],
        modalities=[Modality.TEXT, Modality.AUDIO],
        context_window=0,
        supports_streaming=False,
        supports_tools=False,
        supports_structured_output=False,
        cost_per_1k_input_inr=0.25,  # ~ ₹0.25 per 1K chars
        supported_languages=["hi-IN", "te-IN", "ta-IN", "kn-IN", "mr-IN", "en-IN"],
    ),
    # OpenAI & Anthropic profiles
    "openai/gpt-4o": ModelCapability(
        provider="openai",
        model="gpt-4o",
        services=[CapabilityService.CHAT],
        modalities=[Modality.TEXT, Modality.IMAGE],
        context_window=128000,
        supports_streaming=True,
        supports_tools=True,
        supports_structured_output=True,
        cost_per_1k_input_inr=0.21,
        cost_per_1k_output_inr=0.84,
        supported_languages=["en-IN", "hi-IN"],
    ),
    "fake/fake-fast": ModelCapability(
        provider="fake",
        model="fake-fast",
        services=[CapabilityService.CHAT, CapabilityService.TRANSLATION],
        modalities=[Modality.TEXT],
        context_window=8192,
        supports_streaming=True,
        supports_tools=True,
        supports_structured_output=True,
        cost_per_1k_input_inr=0.0,
        cost_per_1k_output_inr=0.0,
        supported_languages=["en-IN", "hi-IN", "te-IN", "ta-IN", "kn-IN"],
    ),
    "fake/fake-vision": ModelCapability(
        provider="fake",
        model="fake-vision",
        services=[CapabilityService.CHAT],
        modalities=[Modality.TEXT, Modality.IMAGE],
        context_window=16384,
        supports_streaming=True,
        supports_tools=True,
        supports_structured_output=True,
        cost_per_1k_input_inr=0.0,
        cost_per_1k_output_inr=0.0,
        supported_languages=["en-IN", "hi-IN", "te-IN", "ta-IN", "kn-IN"],
    ),
}


def get_model_capability(provider: str, model: str) -> ModelCapability | None:
    key = f"{provider}/{model}"
    if key in REGISTRY:
        return REGISTRY[key]
    for cap in REGISTRY.values():
        if cap.provider == provider and cap.model == model:
            return cap
    return None


def find_best_model_for(
    service: CapabilityService,
    *,
    language: str = "en-IN",
    modality: Modality = Modality.TEXT,
    preferred_provider: str | None = None,
) -> ModelCapability | None:
    """Intelligently match capability requirements to registered models."""
    candidates = [
        cap for cap in REGISTRY.values()
        if service in cap.services
        and modality in cap.modalities
        and (language in cap.supported_languages or language == "en-IN")
    ]
    if preferred_provider:
        preferred = [c for c in candidates if c.provider == preferred_provider]
        if preferred:
            return preferred[0]
    return candidates[0] if candidates else None

"""Vision Service Factory and Orchestrator."""
from __future__ import annotations

import logging
from typing import List

from django.conf import settings

from apps.conversations.models import ConversationAttachment
from apps.llm.vision.base import VisionProvider, VisionProviderUnavailable
from apps.llm.vision.openai_vision import RealVisionProvider
from apps.llm.vision.sarvam_vision import SarvamVisionProvider
from apps.llm.vision.simulated import SimulatedVisionProvider
from apps.llm.vision.types import StructuredVisualAnalysis

logger = logging.getLogger("salaar.vision.service")


class VisionService:
    """Orchestrates genuine multimodal image understanding."""

    @classmethod
    def get_provider(cls) -> VisionProvider:
        """Resolves the configured vision provider, strictly preventing silent simulated fallbacks in production."""
        provider_preference = getattr(settings, "VISION_PROVIDER", "sarvam").strip().lower()

        # 1. Sarvam Vision Provider if explicitly enabled or configured
        sarvam_conf = getattr(settings, "LLM_PROVIDERS", {}).get("sarvam", {})
        sarvam_key = sarvam_conf.get("api_key", "").strip()
        if (getattr(settings, "SARVAM_VISION_ENABLED", False) or provider_preference == "sarvam_vision") and sarvam_key:
            return SarvamVisionProvider(api_key=sarvam_key, model=getattr(settings, "VISION_MODEL", "sarvam-vision"))

        # 2. Check explicit REAL_VISION_PROVIDER or registered OpenAI/Gemini credentials
        openai_conf = getattr(settings, "LLM_PROVIDERS", {}).get("openai", {})
        openai_key = openai_conf.get("api_key", "").strip()
        openai_base = openai_conf.get("base_url", "https://api.openai.com/v1").strip()
        real_provider_name = getattr(settings, "REAL_VISION_PROVIDER", "").strip().lower()

        if openai_key and (real_provider_name in ("", "openai", "gpt-4o") or provider_preference in ("openai", "external")):
            return RealVisionProvider(api_key=openai_key, base_url=openai_base, model="gpt-4o")

        # 3. Check if test simulated provider is explicitly allowed (unit/integration test environment only)
        allow_fake = getattr(settings, "LLM_ALLOW_FAKE_FALLBACK", True)
        if allow_fake and getattr(settings, "VISION_ALLOW_SIMULATED_TEST_PROVIDER", False):
            logger.info("Using simulated vision provider for test environment.")
            return SimulatedVisionProvider(model="simulated-vision-v1")

        # Strict production boundary: Never present fake responses as real image understanding
        raise VisionProviderUnavailable(
            "No vision-capable AI model is currently configured to analyse images. "
            "Please configure a vision provider or connect an API key with vision support.",
            code="vision_unavailable",
        )

    @classmethod
    def analyze(
        cls,
        images: List[ConversationAttachment],
        *,
        prompt: str,
        task: str,
        language: str = "en-IN",
    ) -> StructuredVisualAnalysis:
        provider = cls.get_provider()
        try:
            return provider.analyze(images, prompt=prompt, task=task, language=language)
        except VisionProviderUnavailable:
            # If Sarvam vision was requested but requires private beta, check for configured fallback
            openai_conf = getattr(settings, "LLM_PROVIDERS", {}).get("openai", {})
            openai_key = openai_conf.get("api_key", "").strip()
            if openai_key:
                logger.info("Falling back to OpenAI vision specialist provider.")
                fb_provider = RealVisionProvider(
                    api_key=openai_key,
                    base_url=openai_conf.get("base_url", "https://api.openai.com/v1").strip(),
                    model="gpt-4o",
                )
                return fb_provider.analyze(images, prompt=prompt, task=task, language=language)

            if getattr(settings, "VISION_ALLOW_SIMULATED_TEST_PROVIDER", False):
                logger.info("Falling back to simulated vision provider for test environment.")
                return SimulatedVisionProvider(model="simulated-vision-v1").analyze(
                    images, prompt=prompt, task=task, language=language
                )
            raise

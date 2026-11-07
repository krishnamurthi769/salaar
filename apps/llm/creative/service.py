"""Image Generation and Creative Execution Service."""
from __future__ import annotations

import logging
from typing import List, Optional

from django.conf import settings

from apps.llm.creative.base import (
    ImageGenerationError,
    ImageGenerationProvider,
    ImageGenerationProviderUnavailable,
)
from apps.llm.creative.openai_provider import OpenAIImageProvider
from apps.llm.creative.simulated import SimulatedImageProvider
from apps.llm.creative.types import GeneratedImage, ImageGenerationSettings

logger = logging.getLogger("salaar.creative.service")


class ImageGenerationService:
    """Orchestrates image generation and editing tasks across providers."""

    @classmethod
    def get_provider(cls) -> ImageGenerationProvider:
        provider_preference = getattr(settings, "IMAGE_GENERATION_PROVIDER", "openai").strip().lower()

        # Check configured OpenAI credentials
        openai_conf = getattr(settings, "LLM_PROVIDERS", {}).get("openai", {})
        openai_key = openai_conf.get("api_key", "").strip()
        openai_base = openai_conf.get("base_url", "https://api.openai.com/v1").strip()
        model = getattr(settings, "IMAGE_GENERATION_MODEL", "dall-e-3").strip()

        if openai_key and (provider_preference == "openai"):
            return OpenAIImageProvider(api_key=openai_key, base_url=openai_base, model=model)

        # Check if simulated test provider is allowed
        allow_fake = getattr(settings, "LLM_ALLOW_FAKE_FALLBACK", True)
        if allow_fake and getattr(settings, "CREATIVE_ALLOW_SIMULATED_TEST_PROVIDER", False):
            logger.info("Using simulated image generation provider for test environment.")
            return SimulatedImageProvider(model="simulated-creative-v1")

        # Raise explicit unavailable error in production
        raise ImageGenerationProviderUnavailable(
            "Image generation is currently unconfigured. "
            "Please configure IMAGE_GENERATION_PROVIDER and provide a valid OPENAI_API_KEY with image model access.",
            code="image_generation_unavailable",
        )

    @classmethod
    def generate(
        cls,
        prompt: str,
        *,
        references: Optional[List[bytes]] = None,
        settings_obj: Optional[ImageGenerationSettings] = None,
        conversation_id: Optional[str] = None,
        owner_id: Optional[str] = None,
    ) -> GeneratedImage:
        provider = cls.get_provider()
        return provider.generate(
            prompt,
            references=references,
            settings_obj=settings_obj,
            conversation_id=conversation_id,
            owner_id=owner_id,
        )

    @classmethod
    def edit(
        cls,
        image: bytes,
        instructions: str,
        *,
        mask: Optional[bytes] = None,
        settings_obj: Optional[ImageGenerationSettings] = None,
        conversation_id: Optional[str] = None,
        owner_id: Optional[str] = None,
    ) -> GeneratedImage:
        provider = cls.get_provider()
        return provider.edit(
            image,
            instructions,
            mask=mask,
            settings_obj=settings_obj,
            conversation_id=conversation_id,
            owner_id=owner_id,
        )

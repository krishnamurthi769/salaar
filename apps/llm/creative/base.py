"""Abstract Base Class and Exceptions for Image Generation and Editing."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List, Optional

from apps.llm.creative.types import GeneratedImage, ImageGenerationSettings


class ImageGenerationError(Exception):
    """Base exception for creative image generation failures."""
    code = "image_generation_error"

    def __init__(self, message: str, *, code: str | None = None, retryable: bool = False):
        super().__init__(message)
        self.message = message
        self.code = code or self.code
        self.retryable = retryable


class ImageGenerationProviderUnavailable(ImageGenerationError):
    """Raised when no real image generation provider is configured or reachable."""
    code = "IMAGE_GENERATION_PROVIDER_UNAVAILABLE"


class ImageGenerationProvider(ABC):
    """Abstract interface for image generation and image editing providers."""

    name: str = "base"

    @abstractmethod
    def generate(
        self,
        prompt: str,
        *,
        references: Optional[List[bytes]] = None,
        settings: Optional[ImageGenerationSettings] = None,
        conversation_id: Optional[str] = None,
        owner_id: Optional[str] = None,
    ) -> GeneratedImage:
        """Generates an original high-resolution image artifact from a text prompt."""
        raise NotImplementedError

    @abstractmethod
    def edit(
        self,
        image: bytes,
        instructions: str,
        *,
        mask: Optional[bytes] = None,
        settings: Optional[ImageGenerationSettings] = None,
        conversation_id: Optional[str] = None,
        owner_id: Optional[str] = None,
    ) -> GeneratedImage:
        """Edits an existing image based on conversational instructions."""
        raise NotImplementedError

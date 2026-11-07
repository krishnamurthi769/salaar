"""Abstract Base Class for Vision Providers."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List

from apps.conversations.models import ConversationAttachment
from apps.llm.vision.types import StructuredVisualAnalysis


class VisionError(Exception):
    """Base exception for multimodal vision processing failures."""
    code = "vision_error"

    def __init__(self, message: str, *, code: str | None = None, retryable: bool = False):
        super().__init__(message)
        self.message = message
        self.code = code or self.code
        self.retryable = retryable


class VisionProviderUnavailable(VisionError):
    """Raised when no real vision-capable model is configured."""
    code = "VISION_PROVIDER_UNAVAILABLE"


class VisionProvider(ABC):
    """Provider-independent vision interface."""

    name: str = "base"

    @abstractmethod
    def analyze(
        self,
        images: List[ConversationAttachment],
        *,
        prompt: str,
        task: str,
        language: str = "en-IN",
    ) -> StructuredVisualAnalysis:
        """Analyzes original validated image bytes and returns structured visual findings."""
        raise NotImplementedError

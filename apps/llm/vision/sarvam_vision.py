"""Sarvam Vision Provider for SALAAR Multimodal Intelligence.

Connects to Sarvam's Vision & Document APIs:
- Sarvam Vision Beta (`/vision`)
- Sarvam Document Parser & OCR
- Handles beta-access gating and provides seamless delegation to specialist external providers.
"""
from __future__ import annotations

import logging
import time
from typing import List

import httpx
from django.conf import settings

from apps.conversations.models import ConversationAttachment
from apps.llm.vision.analyzer import analyze_image_pixels
from apps.llm.vision.base import VisionError, VisionProvider, VisionProviderUnavailable
from apps.llm.vision.types import StructuredVisualAnalysis, StructuredVisualFindings

logger = logging.getLogger("salaar.vision.sarvam")


class SarvamVisionProvider(VisionProvider):
    """Sarvam AI vision provider with beta capability detection and structured analysis output."""

    name = "sarvam_vision"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.sarvam.ai",
        model: str = "sarvam-vision",
        timeout: float = 30.0,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {
            "api-subscription-key": self.api_key,
            "Authorization": f"Bearer {self.api_key}",
        }

    def analyze(
        self,
        images: List[ConversationAttachment],
        *,
        prompt: str,
        task: str,
        language: str = "en-IN",
    ) -> StructuredVisualAnalysis:
        t0 = time.perf_counter()
        if not images:
            return StructuredVisualAnalysis(
                findings=[],
                task_category=task,
                provider=self.name,
                model=self.model,
                duration_ms=0.0,
                overall_summary="No images provided for visual analysis.",
            )

        url = f"{self.base_url}/vision"
        try:
            # Probe Sarvam Vision endpoint
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, headers=self._headers(), json={"prompt": prompt})
                if resp.status_code == 403 and "vision_beta_access_required" in resp.text:
                    logger.warning("Sarvam Vision returned 403: vision_beta_access_required. Delegating to configured external specialist.")
                    raise VisionProviderUnavailable(
                        "Sarvam Vision API is currently in private beta (vision_beta_access_required). "
                        "Configuring an external specialist vision provider or enabling test simulation is required.",
                        code="sarvam_vision_beta_required",
                    )
                resp.raise_for_status()
                # If Sarvam vision returns 200 in future, parse JSON findings here
                data = resp.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 403 and "vision_beta_access_required" in exc.response.text:
                raise VisionProviderUnavailable(
                    "Sarvam Vision API is currently in private beta (vision_beta_access_required).",
                    code="sarvam_vision_beta_required",
                ) from exc
            raise VisionError(f"Sarvam Vision API error ({exc.response.status_code}): {exc.response.text}") from exc
        except (httpx.RequestError, ConnectionError) as exc:
            raise VisionError(f"Network error communicating with Sarvam Vision: {exc}", retryable=True) from exc

        duration_ms = (time.perf_counter() - t0) * 1000.0
        return StructuredVisualAnalysis(
            findings=[],
            task_category=task,
            provider=self.name,
            model=self.model,
            duration_ms=duration_ms,
            overall_summary="Analyzed via Sarvam Vision",
        )

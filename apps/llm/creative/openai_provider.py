"""OpenAI DALL-E & Image API Provider for Creative Execution."""
from __future__ import annotations

import base64
import logging
import os
import time
import uuid
from typing import List, Optional

import httpx
from django.conf import settings

from apps.llm.creative.base import ImageGenerationError, ImageGenerationProvider, ImageGenerationProviderUnavailable
from apps.llm.creative.types import GeneratedImage, ImageGenerationSettings

logger = logging.getLogger("salaar.creative.openai")

# Standard pricing in USD -> INR (86.0 INR/USD conversion estimate)
# DALL-E 3 Standard 1024x1024 = $0.040 (~₹3.44)
# DALL-E 3 HD 1024x1024 = $0.080 (~₹6.88)
INR_PER_USD = 86.0
DALLE3_STANDARD_USD = 0.040
DALLE3_HD_USD = 0.080


class OpenAIImageProvider(ImageGenerationProvider):
    name = "openai"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        model: str = "dall-e-3",
        timeout: float = 60.0,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def generate(
        self,
        prompt: str,
        *,
        references: Optional[List[bytes]] = None,
        settings_obj: Optional[ImageGenerationSettings] = None,
        conversation_id: Optional[str] = None,
        owner_id: Optional[str] = None,
    ) -> GeneratedImage:
        cfg = settings_obj or ImageGenerationSettings()
        t0 = time.perf_counter()

        url = f"{self.base_url}/images/generations"
        payload = {
            "model": self.model,
            "prompt": prompt,
            "n": 1,
            "size": cfg.size if cfg.size in ("1024x1024", "1024x1792", "1792x1024") else "1024x1024",
            "quality": cfg.quality if cfg.quality in ("standard", "hd") else "standard",
            "style": cfg.style if cfg.style in ("vivid", "natural") else "vivid",
            "response_format": "b64_json",
        }

        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, headers=self._headers(), json=payload)
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPStatusError as exc:
            msg = exc.response.text
            logger.error("OpenAI image generation failed (%s): %s", exc.response.status_code, msg)
            raise ImageGenerationError(f"OpenAI image generation failed: {msg}") from exc
        except Exception as exc:
            raise ImageGenerationError(f"Failed to communicate with image generation provider: {exc}", retryable=True) from exc

        duration_ms = (time.perf_counter() - t0) * 1000.0
        item = data["data"][0]
        b64 = item.get("b64_json")
        revised = item.get("revised_prompt", prompt)
        img_bytes = base64.b64decode(b64)

        # Store to media directory
        img_id = str(uuid.uuid4())
        media_root = getattr(settings, "MEDIA_ROOT", "media")
        rel_dir = os.path.join("creative", "generated")
        abs_dir = os.path.join(media_root, rel_dir)
        os.makedirs(abs_dir, exist_ok=True)
        filename = f"gen_{img_id}.png"
        abs_path = os.path.join(abs_dir, filename)

        with open(abs_path, "wb") as f:
            f.write(img_bytes)

        url_prefix = getattr(settings, "MEDIA_URL", "/media/").rstrip("/")
        file_url = f"{url_prefix}/{rel_dir.replace('\\', '/')}/{filename}"

        cost_usd = DALLE3_HD_USD if cfg.quality == "hd" else DALLE3_STANDARD_USD
        cost_inr = cost_usd * INR_PER_USD

        return GeneratedImage(
            id=img_id,
            filename=filename,
            file_path=abs_path,
            url=file_url,
            prompt=prompt,
            revised_prompt=revised,
            provider=self.name,
            model=self.model,
            width=1024,
            height=1024,
            format="png",
            latency_ms=duration_ms,
            cost_inr=cost_inr,
            is_simulated=False,
            conversation_id=conversation_id,
            owner_id=owner_id,
        )

    def edit(
        self,
        image: bytes,
        instructions: str,
        *,
        mask: Optional[bytes] = None,
        settings_obj: Optional[ImageGenerationSettings] = None,
        conversation_id: Optional[str] = None,
        owner_id: Optional[str] = None,
    ) -> GeneratedImage:
        cfg = settings_obj or ImageGenerationSettings()
        t0 = time.perf_counter()

        url = f"{self.base_url}/images/edits"
        files = {
            "image": ("image.png", image, "image/png"),
            "prompt": (None, instructions),
            "model": (None, "dall-e-2"),  # edits API currently requires dall-e-2
            "n": (None, "1"),
            "size": (None, "1024x1024"),
            "response_format": (None, "b64_json"),
        }
        if mask:
            files["mask"] = ("mask.png", mask, "image/png")

        headers = {"Authorization": f"Bearer {self.api_key}"}

        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, headers=headers, files=files)
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPStatusError as exc:
            msg = exc.response.text
            logger.error("OpenAI image edit failed (%s): %s", exc.response.status_code, msg)
            raise ImageGenerationError(f"OpenAI image edit failed: {msg}") from exc
        except Exception as exc:
            raise ImageGenerationError(f"Failed to communicate with image edit provider: {exc}", retryable=True) from exc

        duration_ms = (time.perf_counter() - t0) * 1000.0
        item = data["data"][0]
        img_bytes = base64.b64decode(item.get("b64_json"))

        img_id = str(uuid.uuid4())
        media_root = getattr(settings, "MEDIA_ROOT", "media")
        rel_dir = os.path.join("creative", "edited")
        abs_dir = os.path.join(media_root, rel_dir)
        os.makedirs(abs_dir, exist_ok=True)
        filename = f"edit_{img_id}.png"
        abs_path = os.path.join(abs_dir, filename)

        with open(abs_path, "wb") as f:
            f.write(img_bytes)

        url_prefix = getattr(settings, "MEDIA_URL", "/media/").rstrip("/")
        file_url = f"{url_prefix}/{rel_dir.replace('\\', '/')}/{filename}"

        cost_inr = 0.020 * INR_PER_USD

        return GeneratedImage(
            id=img_id,
            filename=filename,
            file_path=abs_path,
            url=file_url,
            prompt=instructions,
            revised_prompt=instructions,
            provider=self.name,
            model="dall-e-2",
            width=1024,
            height=1024,
            format="png",
            latency_ms=duration_ms,
            cost_inr=cost_inr,
            is_simulated=False,
            conversation_id=conversation_id,
            owner_id=owner_id,
        )

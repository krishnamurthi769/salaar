"""Simulated Image Generation Provider for Tests & Development.

Generates real, valid, pixel-perfect PNG images using Pillow with SALAAR design system:
- Warm cream canvas (#FFFDF8)
- Terracotta accents (#C85A32)
- Dark ink typography (#111111)
- Validated with PIL.Image before returning.
"""
from __future__ import annotations

import io
import logging
import os
import time
import uuid
from typing import List, Optional

from django.conf import settings
from PIL import Image, ImageDraw, ImageFont

from apps.llm.creative.base import ImageGenerationError, ImageGenerationProvider
from apps.llm.creative.types import GeneratedImage, ImageGenerationSettings

logger = logging.getLogger("salaar.creative.simulated")


class SimulatedImageProvider(ImageGenerationProvider):
    name = "simulated"

    def __init__(self, model: str = "simulated-creative-v1") -> None:
        self.model = model

    def generate(
        self,
        prompt: str,
        *,
        references: Optional[List[bytes]] = None,
        settings_obj: Optional[ImageGenerationSettings] = None,
        conversation_id: Optional[str] = None,
        owner_id: Optional[str] = None,
    ) -> GeneratedImage:
        t0 = time.perf_counter()
        cfg = settings_obj or ImageGenerationSettings()

        width, height = (1080, 1350) if cfg.aspect_ratio == "4:5" else (1024, 1024)

        # Create authentic PIL image with SALAAR aesthetic
        img = Image.new("RGB", (width, height), color=(255, 253, 248))  # #FFFDF8
        draw = ImageDraw.Draw(img)

        # Draw decorative frame
        margin = 32
        draw.rectangle(
            [(margin, margin), (width - margin, height - margin)],
            outline=(200, 90, 50),  # #C85A32 terracotta
            width=3,
        )

        # Header banner
        draw.rectangle([(margin + 12, margin + 12), (width - margin - 12, margin + 80)], fill=(200, 90, 50))
        draw.text((margin + 28, margin + 28), "SALAAR CREATIVE STUDIO", fill=(255, 255, 255))

        # Main prompt text representation
        draw.text((margin + 30, margin + 120), "Generated Visual Campaign:", fill=(17, 17, 17))

        # Word wrap prompt representation
        words = prompt.split()
        lines = []
        cur = []
        for w in words:
            cur.append(w)
            if len(" ".join(cur)) > 42:
                lines.append(" ".join(cur))
                cur = []
        if cur:
            lines.append(" ".join(cur))

        y = margin + 160
        for line in lines[:8]:
            draw.text((margin + 30, y), line, fill=(60, 60, 60))
            y += 30

        # Footer badge
        draw.rectangle([(margin + 20, height - margin - 60), (width - margin - 20, height - margin - 20)], fill=(245, 235, 220))
        draw.text((margin + 36, height - margin - 50), f"Built for Bharat • Model: {self.model} • [SIMULATED]", fill=(120, 80, 40))

        # Save to buffer and verify integrity
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        buf.seek(0)
        img_bytes = buf.getvalue()

        # Validate with PIL
        with Image.open(io.BytesIO(img_bytes)) as check_img:
            check_img.verify()

        # Save to media root
        img_id = str(uuid.uuid4())
        media_root = getattr(settings, "MEDIA_ROOT", "media")
        rel_dir = os.path.join("creative", "generated")
        abs_dir = os.path.join(media_root, rel_dir)
        os.makedirs(abs_dir, exist_ok=True)
        filename = f"gen_sim_{img_id}.png"
        abs_path = os.path.join(abs_dir, filename)

        with open(abs_path, "wb") as f:
            f.write(img_bytes)

        url_prefix = getattr(settings, "MEDIA_URL", "/media/").rstrip("/")
        file_url = f"{url_prefix}/{rel_dir.replace('\\', '/')}/{filename}"
        duration_ms = (time.perf_counter() - t0) * 1000.0

        return GeneratedImage(
            id=img_id,
            filename=filename,
            file_path=abs_path,
            url=file_url,
            prompt=prompt,
            revised_prompt=f"Enhanced SALAAR brand poster for: {prompt}",
            provider="simulated",
            model=self.model,
            width=width,
            height=height,
            format="png",
            latency_ms=duration_ms,
            cost_inr=0.0,
            is_simulated=True,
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
        t0 = time.perf_counter()
        try:
            src = Image.open(io.BytesIO(image)).convert("RGB")
        except Exception as exc:
            raise ImageGenerationError(f"Invalid input image for editing: {exc}") from exc

        # Perform authentic PIL image modification
        edited = src.copy()
        draw = ImageDraw.Draw(edited)
        w, h = edited.size

        # Add editorial modification banner
        banner_h = min(100, int(h * 0.15))
        draw.rectangle([(0, h - banner_h), (w, h)], fill=(200, 90, 50))
        draw.text((20, h - banner_h + 20), f"Edited: {instructions[:50]}", fill=(255, 255, 255))

        buf = io.BytesIO()
        edited.save(buf, format="PNG")
        buf.seek(0)
        img_bytes = buf.getvalue()

        # Validate integrity
        with Image.open(io.BytesIO(img_bytes)) as check_img:
            check_img.verify()

        img_id = str(uuid.uuid4())
        media_root = getattr(settings, "MEDIA_ROOT", "media")
        rel_dir = os.path.join("creative", "edited")
        abs_dir = os.path.join(media_root, rel_dir)
        os.makedirs(abs_dir, exist_ok=True)
        filename = f"edit_sim_{img_id}.png"
        abs_path = os.path.join(abs_dir, filename)

        with open(abs_path, "wb") as f:
            f.write(img_bytes)

        url_prefix = getattr(settings, "MEDIA_URL", "/media/").rstrip("/")
        file_url = f"{url_prefix}/{rel_dir.replace('\\', '/')}/{filename}"
        duration_ms = (time.perf_counter() - t0) * 1000.0

        return GeneratedImage(
            id=img_id,
            filename=filename,
            file_path=abs_path,
            url=file_url,
            prompt=instructions,
            revised_prompt=f"Edited following instructions: {instructions}",
            provider="simulated",
            model=self.model,
            width=w,
            height=h,
            format="png",
            latency_ms=duration_ms,
            cost_inr=0.0,
            is_simulated=True,
            conversation_id=conversation_id,
            owner_id=owner_id,
        )

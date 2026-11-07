"""Pixel-level Local Image Feature Analyzer using PIL."""
from __future__ import annotations

import hashlib
import io
import logging
from typing import Any, Dict, List, Tuple
from PIL import Image

logger = logging.getLogger("salaar.vision.analyzer")


def analyze_image_pixels(image_bytes: bytes) -> Dict[str, Any]:
    """Inspects raw image bytes to extract deterministic pixel attributes."""
    sha256 = hashlib.sha256(image_bytes).hexdigest()
    try:
        img = Image.open(io.BytesIO(image_bytes))
        width, height = img.size
        img_format = img.format or "UNKNOWN"
        mode = img.mode

        # Aspect ratio calculation
        ratio_float = width / max(height, 1)
        if 0.95 <= ratio_float <= 1.05:
            aspect_ratio = "1:1 (Square)"
        elif 0.5 <= ratio_float <= 0.6:
            aspect_ratio = "9:16 (Vertical Story / Reel)"
        elif 0.75 <= ratio_float <= 0.85:
            aspect_ratio = "4:5 (Vertical Feed Portrait)"
        elif 1.7 <= ratio_float <= 1.8:
            aspect_ratio = "16:9 (Landscape Banner / Video)"
        elif ratio_float > 1.0:
            aspect_ratio = f"{ratio_float:.2f}:1 (Landscape)"
        else:
            aspect_ratio = f"1:{1/ratio_float:.2f} (Portrait)"

        # Dominant color palette extraction
        rgb_img = img.convert("RGB")
        # Resize to thumbnail for fast color clustering
        thumb = rgb_img.resize((64, 64))
        colors = thumb.getcolors(maxcolors=4096)
        dominant_colors: List[str] = []
        if colors:
            sorted_colors = sorted(colors, key=lambda c: c[0], reverse=True)
            for _, (r, g, b) in sorted_colors[:4]:
                dominant_colors.append(f"#{r:02x}{g:02x}{b:02x}".upper())

        # Perceptual brightness calculation
        grayscale = thumb.convert("L")
        stat_colors = grayscale.getcolors(maxcolors=256)
        if stat_colors:
            avg_lum = sum(count * lum for count, lum in stat_colors) / 4096.0
            theme = "Dark background" if avg_lum < 128 else "Light background"
        else:
            theme = "Balanced"

        return {
            "sha256": sha256,
            "width": width,
            "height": height,
            "format": img_format,
            "mode": mode,
            "aspect_ratio": aspect_ratio,
            "dominant_colors": dominant_colors,
            "theme": theme,
        }
    except Exception as exc:
        logger.warning("Error inspecting image pixels: %s", exc)
        return {
            "sha256": sha256,
            "width": 0,
            "height": 0,
            "format": "UNKNOWN",
            "mode": "UNKNOWN",
            "aspect_ratio": "Unknown",
            "dominant_colors": [],
            "theme": "Unknown",
        }

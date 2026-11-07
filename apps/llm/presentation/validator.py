"""PowerPoint File Programmatic Integrity Validator."""
from __future__ import annotations

import logging
import os
from typing import Any, Dict

from pptx import Presentation

logger = logging.getLogger("salaar.presentation.validator")


class PresentationValidationError(Exception):
    pass


def validate_presentation_file(file_path: str) -> Dict[str, Any]:
    """Opens a .pptx file programmatically with python-pptx, verifies slide count, shapes, and readability."""
    if not os.path.exists(file_path):
        raise PresentationValidationError(f"Presentation file does not exist: {file_path}")

    if os.path.getsize(file_path) == 0:
        raise PresentationValidationError(f"Presentation file is empty (0 bytes): {file_path}")

    try:
        prs = Presentation(file_path)
    except Exception as exc:
        raise PresentationValidationError(f"Corrupt or invalid PowerPoint file format: {exc}") from exc

    slide_count = len(prs.slides)
    if slide_count == 0:
        raise PresentationValidationError("Presentation contains 0 slides.")

    titles = []
    total_shapes = 0
    has_charts = False

    for idx, slide in enumerate(prs.slides, start=1):
        shapes = slide.shapes
        total_shapes += len(shapes)
        slide_title = ""
        for shape in shapes:
            if shape.has_text_frame:
                text = shape.text_frame.text.strip()
                if text and not slide_title:
                    slide_title = text.split("\n")[0]
            if shape.has_chart:
                has_charts = True
        titles.append(slide_title or f"Slide {idx}")

    return {
        "valid": True,
        "slide_count": slide_count,
        "total_shapes": total_shapes,
        "has_charts": has_charts,
        "titles": titles,
        "file_size": os.path.getsize(file_path),
    }

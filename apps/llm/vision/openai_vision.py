"""Real Vision Provider using OpenAI or OpenAI-compatible Vision APIs."""
from __future__ import annotations

import base64
import json
import logging
import time
from typing import Any, Dict, List

import httpx

from apps.conversations.models import ConversationAttachment
from apps.llm.vision.analyzer import analyze_image_pixels
from apps.llm.vision.base import VisionError, VisionProvider
from apps.llm.vision.types import StructuredVisualAnalysis, StructuredVisualFindings

logger = logging.getLogger("salaar.vision.real")


VISION_EXTRACTION_SCHEMA = """
You are SALAAR's specialized Vision Inspection Engine.
Analyze the attached images thoroughly and return a valid JSON object with the following structure:
{
  "findings": [
    {
      "image_order": 1,
      "image_type": "poster | invoice | chart | screenshot | photo | diagram | document | other",
      "main_subject": "Brief description of the main subject",
      "visible_text": ["exact line 1", "headline 2", "offer 3"],
      "visible_objects": ["object A", "person B", "element C"],
      "brands_and_logos": ["Brand Name", "Logo Text"],
      "design_style": "minimalist / bold / corporate / illustrative / photographic",
      "dominant_colors": ["#HEX1", "#HEX2"],
      "intended_audience": "Target demographic or audience",
      "key_message": "Core value proposition or call to action",
      "uncertainties": ["any blurred or ambiguous parts"]
    }
  ],
  "overall_summary": "High-level summary across all images"
}
"""


class RealVisionProvider(VisionProvider):
    name = "openai"

    def __init__(self, *, api_key: str, base_url: str = "https://api.openai.com/v1", model: str = "gpt-4o"):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model

    def analyze(
        self,
        images: List[ConversationAttachment],
        *,
        prompt: str,
        task: str,
        language: str = "en-IN",
    ) -> StructuredVisualAnalysis:
        if not images:
            return StructuredVisualAnalysis(
                findings=[],
                task_category=task,
                provider=self.name,
                model=self.model,
                overall_summary="No images provided for analysis.",
            )

        start_time = time.monotonic()
        content_parts: List[Dict[str, Any]] = [
            {
                "type": "text",
                "text": f"{VISION_EXTRACTION_SCHEMA}\n\nFounder Task Context: {prompt}\nTarget Language: {language}\nImage Count: {len(images)}",
            }
        ]

        pixel_data_by_id: Dict[str, Dict[str, Any]] = {}
        for idx, img_att in enumerate(images, start=1):
            try:
                img_att.file.seek(0)
                raw_bytes = img_att.file.read()
                img_att.file.seek(0)
                pixel_info = analyze_image_pixels(raw_bytes)
                pixel_data_by_id[str(img_att.id)] = pixel_info

                b64 = base64.b64encode(raw_bytes).decode("ascii")
                data_uri = f"data:{img_att.content_type};base64,{b64}"
                content_parts.append({
                    "type": "image_url",
                    "image_url": {"url": data_uri, "detail": "high"},
                })
            except Exception as exc:
                logger.error("Failed to read image bytes for %s: %s", img_att.id, exc)
                raise VisionError(f"Could not read image attachment {img_att.filename}: {exc}")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": content_parts}],
            "response_format": {"type": "json_object"},
            "max_tokens": 2048,
            "temperature": 0.1,
        }

        try:
            with httpx.Client(timeout=45.0) as client:
                res = client.post(f"{self.base_url}/chat/completions", headers=headers, json=payload)
                if res.status_code != 200:
                    raise VisionError(f"Real vision provider returned {res.status_code}: {res.text[:300]}")
                data = res.json()
        except httpx.HTTPError as exc:
            raise VisionError(f"Vision provider network error: {exc}")

        duration = (time.monotonic() - start_time) * 1000.0
        usage = data.get("usage", {})
        tokens_in = int(usage.get("prompt_tokens", 0))
        tokens_out = int(usage.get("completion_tokens", 0))
        # Standard GPT-4o pricing: ~₹0.21 / 1K in, ₹0.84 / 1K out
        cost_inr = (tokens_in * 0.00021) + (tokens_out * 0.00084)

        raw_choice = data.get("choices", [{}])[0].get("message", {}).get("content", "{}")
        try:
            parsed = json.loads(raw_choice)
        except Exception:
            parsed = {"findings": [], "overall_summary": raw_choice}

        findings_list = parsed.get("findings", [])
        structured_findings: List[StructuredVisualFindings] = []

        for idx, img_att in enumerate(images, start=1):
            f_item = findings_list[idx - 1] if idx - 1 < len(findings_list) else {}
            pixel_info = pixel_data_by_id.get(str(img_att.id), {})

            findings = StructuredVisualFindings(
                image_id=str(img_att.id),
                image_order=idx,
                filename=img_att.filename,
                sha256=pixel_info.get("sha256", ""),
                image_type=f_item.get("image_type", "image"),
                main_subject=f_item.get("main_subject", f"Image #{idx}"),
                visible_text=f_item.get("visible_text", []),
                visible_objects=f_item.get("visible_objects", []),
                brands_and_logos=f_item.get("brands_and_logos", []),
                design_style=f_item.get("design_style", pixel_info.get("theme", "")),
                dominant_colors=f_item.get("dominant_colors", pixel_info.get("dominant_colors", [])),
                intended_audience=f_item.get("intended_audience", ""),
                key_message=f_item.get("key_message", ""),
                uncertainties=f_item.get("uncertainties", []),
                dimensions=(pixel_info.get("width", 0), pixel_info.get("height", 0)),
                aspect_ratio=pixel_info.get("aspect_ratio", ""),
            )
            findings.evidence_summary = findings.to_evidence_text()
            structured_findings.append(findings)

        return StructuredVisualAnalysis(
            findings=structured_findings,
            task_category=task,
            provider=self.name,
            model=self.model,
            duration_ms=round(duration, 2),
            tokens_used=tokens_in + tokens_out,
            cost_inr=round(cost_inr, 4),
            is_simulated=False,
            overall_summary=parsed.get("overall_summary", ""),
        )

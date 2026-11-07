"""Data contracts and schemas for SALAAR Creative Execution Subsystem."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class ImageGenerationSettings:
    """Settings controlling image generation and editing."""
    size: str = "1024x1024"
    quality: str = "standard"  # standard, hd
    style: str = "vivid"        # vivid, natural, editorial
    aspect_ratio: str = "1:1"   # 1:1, 4:5, 16:9
    format: str = "png"
    theme: str = "salaar"       # salaar (cream/terracotta), modern_dark, clean_white
    extra_params: Dict[str, Any] = field(default_factory=dict)


@dataclass
class GeneratedImage:
    """Contract for a verified generated or edited visual artifact."""
    id: str
    filename: str
    file_path: str
    url: str
    prompt: str
    revised_prompt: str
    provider: str
    model: str
    width: int
    height: int
    format: str
    latency_ms: float
    cost_inr: float
    is_simulated: bool = False
    conversation_id: Optional[str] = None
    owner_id: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_summary_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "filename": self.filename,
            "url": self.url,
            "width": self.width,
            "height": self.height,
            "provider": self.provider,
            "model": self.model,
            "latency_ms": round(self.latency_ms, 2),
            "cost_inr": round(self.cost_inr, 4),
            "is_simulated": self.is_simulated,
            "prompt": self.prompt,
        }

"""Data Contracts for PowerPoint Presentation Subsystem."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class SlideContent:
    """Individual slide data model."""
    slide_type: str = "content"  # title, content, metrics, chart, comparison, closing
    title: str = ""
    subtitle: Optional[str] = None
    bullets: List[str] = field(default_factory=list)
    key_takeaway: Optional[str] = None
    metrics: Optional[List[Dict[str, str]]] = None  # [{"label": "ARR", "value": "₹48.2L", "delta": "+140%"}]
    chart_type: Optional[str] = None  # bar, column, line
    chart_data: Optional[Dict[str, Any]] = None  # {"categories": [...], "series": [{"name": ..., "values": [...]}]}
    image_path: Optional[str] = None
    source_reference: Optional[str] = None


@dataclass
class PresentationOutline:
    """Aggregate outline and structured content for a presentation deck."""
    title: str
    subtitle: str = ""
    audience: str = "Founders & Investors"
    deck_type: str = "pitch_deck"  # pitch_deck, business_review, strategy_proposal, etc.
    slides: List[SlideContent] = field(default_factory=list)
    theme: str = "salaar"  # salaar, minimal_dark, corporate_light
    author: str = "SALAAR by Starto India"

    @property
    def slide_count(self) -> int:
        return len(self.slides)


@dataclass
class PresentationArtifact:
    """Delivered presentation artifact with verifiable metadata and download URL."""
    id: str
    title: str
    filename: str
    file_path: str
    download_url: str
    slide_count: int
    deck_type: str
    theme: str
    outline: List[str]
    file_size_bytes: int
    is_valid: bool = True
    created_at: str = ""
    conversation_id: Optional[str] = None
    owner_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "filename": self.filename,
            "download_url": self.download_url,
            "slide_count": self.slide_count,
            "deck_type": self.deck_type,
            "theme": self.theme,
            "outline": self.outline,
            "file_size_bytes": self.file_size_bytes,
            "is_valid": self.is_valid,
        }

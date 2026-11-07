"""Types and Data Contracts for SALAAR Vision Subsystem."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, List, Optional, Tuple


@dataclass
class StructuredVisualFindings:
    """Rigorous structured findings extracted from an individual image's pixels and visual layout."""
    image_id: str
    image_order: int
    filename: str
    sha256: str
    image_type: str  # poster, invoice, chart, screenshot, photo, diagram, document, other
    main_subject: str
    visible_text: List[str] = field(default_factory=list)
    visible_objects: List[str] = field(default_factory=list)
    brands_and_logos: List[str] = field(default_factory=list)
    design_style: str = ""
    dominant_colors: List[str] = field(default_factory=list)
    intended_audience: str = ""
    key_message: str = ""
    uncertainties: List[str] = field(default_factory=list)
    dimensions: Tuple[int, int] = (0, 0)
    aspect_ratio: str = ""
    evidence_summary: str = ""
    # Grounding & Epistemic integrity (Phase 06.3.3)
    observed_details: List[str] = field(default_factory=list)
    inferred_details: List[str] = field(default_factory=list)
    unknown_details: List[str] = field(default_factory=list)
    call_to_action: str = ""
    contact_details: str = ""
    ocr_confidence: float = 1.0

    def to_evidence_text(self) -> str:
        """Serializes findings into an evidence block for agent orchestration and critic verification."""
        lines = [
            f"Image #{self.image_order} ({self.filename}, type: {self.image_type}):",
            f"- Main Subject: {self.main_subject}",
            f"- Key Message: {self.key_message}",
        ]
        if self.visible_text:
            lines.append(f"- Visible Text/Copy: {'; '.join(self.visible_text[:10])}")
        if self.visible_objects:
            lines.append(f"- Visible Elements: {', '.join(self.visible_objects[:8])}")
        if self.brands_and_logos:
            lines.append(f"- Brands & Entities: {', '.join(self.brands_and_logos)}")
        if self.dominant_colors:
            lines.append(f"- Dominant Colors: {', '.join(self.dominant_colors)}")
        if self.design_style:
            lines.append(f"- Design Style: {self.design_style}")
        if self.intended_audience:
            lines.append(f"- Intended Audience: {self.intended_audience}")
        if self.call_to_action:
            lines.append(f"- Call To Action (Visible): {self.call_to_action}")
        if self.contact_details:
            lines.append(f"- Contact / Links (Visible): {self.contact_details}")
        # Epistemic separation
        if self.observed_details:
            lines.append(f"- OBSERVED (Verified Visible): {'; '.join(self.observed_details)}")
        if self.inferred_details:
            lines.append(f"- INFERRED (Reasonable Context): {'; '.join(self.inferred_details)}")
        if self.unknown_details:
            lines.append(f"- UNKNOWN (Not in Image): {'; '.join(self.unknown_details)}")
        if self.uncertainties:
            lines.append(f"- Uncertain / Unreadable Elements: {'; '.join(self.uncertainties)}")
        return "\n".join(lines)


@dataclass
class StructuredVisualAnalysis:
    """Aggregate multimodal visual analysis across one or more attachments."""
    findings: List[StructuredVisualFindings]
    task_category: str
    provider: str
    model: str
    duration_ms: float = 0.0
    tokens_used: int = 0
    cost_inr: Optional[float] = None
    is_simulated: bool = False
    overall_summary: str = ""

    @property
    def image_count(self) -> int:
        return len(self.findings)

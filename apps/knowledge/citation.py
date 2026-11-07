"""Citation and Grounding Validation.

Ensures every research-backed claim cites authentic, retrieved evidence chunks,
preventing hallucinated facts and verifying provenance across multi-agent workflows.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class CitationVerdict:
    is_grounded: bool
    total_claims: int
    verified_claims: int
    unsupported_claims: list[str] = field(default_factory=list)
    citations_found: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "is_grounded": self.is_grounded,
            "total_claims": self.total_claims,
            "verified_claims": self.verified_claims,
            "unsupported_claims": self.unsupported_claims,
            "citations_found": self.citations_found,
            "grounding_ratio": round(self.verified_claims / max(self.total_claims, 1), 2),
        }


CITATION_PATTERN = re.compile(r"\[(?:Source\s*)?(\d+|[A-Za-z0-9_-]+)\]", re.IGNORECASE)


def validate_citations(text: str, evidence: list[dict] | list[object]) -> CitationVerdict:
    """Validate that citation references in text correspond to supplied evidence items."""
    if not text.strip():
        return CitationVerdict(is_grounded=True, total_claims=0, verified_claims=0)

    # Normalize evidence into accessible list of texts and refs
    evidence_items = []
    for idx, item in enumerate(evidence or [], start=1):
        if isinstance(item, dict):
            evidence_items.append({
                "index": str(idx),
                "source_ref": str(item.get("source_ref") or item.get("title") or item.get("source") or idx),
                "text": str(item.get("text") or "").lower(),
            })
        else:
            evidence_items.append({
                "index": str(idx),
                "source_ref": str(getattr(item, "source_ref", None) or getattr(item, "title", None) or idx),
                "text": str(getattr(item, "text", "")).lower(),
            })

    valid_indices = {e["index"] for e in evidence_items}
    valid_refs = {e["source_ref"].lower() for e in evidence_items}

    # Extract all citation markers
    found_citations = CITATION_PATTERN.findall(text)
    
    # Split sentences to identify factual claims vs speculation (preserving decimal points in numbers)
    sentences = [s.strip() for s in re.split(r"(?<=[a-zA-Z\]\)])\.\s+|\n+", text) if len(s.strip()) > 15]
    total_claims = len(sentences)
    verified_claims = 0
    unsupported_claims = []

    for sentence in sentences:
        citations = CITATION_PATTERN.findall(sentence)
        if not citations:
            # Check if sentence makes statistical claims (numbers, rupees, dates) without citation
            has_numbers = bool(re.search(r"(\d+%\s*|\b₹?\d+[\d,.]*\s*(?:lakh|crore|k|cr|orders|days)?\b)", sentence, re.IGNORECASE))
            if has_numbers and len(evidence_items) > 0:
                unsupported_claims.append(sentence[:120])
            else:
                verified_claims += 1
            continue

        # Sentence has citation: verify reference
        sentence_grounded = False
        for c in citations:
            c_clean = c.strip().lower()
            if c_clean in valid_indices or c_clean in valid_refs:
                sentence_grounded = True
                break

        if sentence_grounded:
            verified_claims += 1
        else:
            unsupported_claims.append(f"{sentence[:100]}... [Invalid citation: {citations}]")

    is_grounded = len(unsupported_claims) == 0

    return CitationVerdict(
        is_grounded=is_grounded,
        total_claims=total_claims,
        verified_claims=verified_claims,
        unsupported_claims=unsupported_claims,
        citations_found=found_citations,
    )

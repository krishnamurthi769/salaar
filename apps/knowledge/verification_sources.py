"""DEF-CC-024: the extra sources verify() checks an answer against, for documents attached to the conversation.

The prompt gets the retrieved segments (a focused prompt is what G2 was for). Verification also gets every other
segment of the document, each as a separate source, so a true claim from a part retrieval did not keep is not judged
unsupported. Spec: DEF-CC-024_SPEC.md v0.3 (SIGN-06), D1 amended in §12 (SIGN-07): every segment, not the whole text.

Why every segment and not the whole text: verify() accepts a figure if it appears anywhere in a source (DEF-CC-025).
Measured, the whole text accepts 285 of 630 wrong figures and every segment 135. Segment boundaries are a cheap
stand-in for "near the claim's wording", not the design; DEF-CC-025 is the real fix.

Attachments only, never the Knowledge Base: KB text passes quarantine and applicability, and expanding a KB hit to its
whole document would re-admit text SALAAR deliberately excluded.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from django.conf import settings

from apps.knowledge.attachment_retrieval import _format_location
from apps.knowledge.retrieval import Evidence


@dataclass
class SupportSet:
    evidence: list = field(default_factory=list)   # one Evidence per segment of each eligible attachment
    limited: list = field(default_factory=list)    # one disclosure sentence per document not checked in full
    chars: int = 0


def _name(attachment) -> str:
    return getattr(attachment, "filename", "") or "the attached document"


def _units(attachment) -> list[tuple[str, str]]:
    """(location, text) for every non-empty segment; legacy rows with no segments fall back to paragraphs, as
    retrieval does (`attachment_retrieval.retrieve_attachment_segments`)."""
    segments = getattr(attachment, "segments", None) or []
    if segments:
        return [(_format_location(seg), (seg.get("text") or "").strip()) for seg in segments
                if (seg.get("text") or "").strip()]
    text = (getattr(attachment, "extracted_text", "") or "").strip()
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    return [(f"part {i + 1}" if len(paragraphs) > 1 else "", p) for i, p in enumerate(paragraphs)]


def build_support_evidence(doc_attachments, *, retrieved, kept, per_doc_cap: int | None = None,
                           total_cap: int | None = None) -> SupportSet:
    """Every segment of every eligible attachment, within the caps, in a fixed order.

    * Eligible: every document attachment the turn searched, except one whose retrieved segments were ALL
      rejected (present in `retrieved`, absent from `kept`). One that contributed no segment is eligible,
      as every attachment was before G2.
    * Order: most retrieved segments first, ties by attachment order; segments in document order.
    * A document's size is the sum of its segments' text. Over `per_doc_cap`, or past `total_cap` together: none
      of its segments are added and none is truncated. A disclosure sentence says so, and that document is checked
      only against its retrieved segments.
    """
    per_doc_cap = settings.VERIFY_FULLTEXT_DOC_MAX_CHARS if per_doc_cap is None else per_doc_cap
    total_cap = settings.VERIFY_FULLTEXT_TOTAL_MAX_CHARS if total_cap is None else total_cap

    def owner(item) -> str:
        return str(getattr(item, "attachment_id", "") or "")

    retrieved_count: dict[str, int] = {}
    for item in retrieved or ():
        if owner(item):
            retrieved_count[owner(item)] = retrieved_count.get(owner(item), 0) + 1
    kept_ids = {owner(item) for item in (kept or ()) if owner(item)}

    candidates = []
    for position, attachment in enumerate(doc_attachments or ()):
        if getattr(attachment, "is_image", False):
            continue
        att_id = str(attachment.id)
        if retrieved_count.get(att_id) and att_id not in kept_ids:
            continue                                   # applicability rejected every retrieved segment
        units = _units(attachment)
        if units:
            candidates.append((-retrieved_count.get(att_id, 0), position, attachment, units))
    candidates.sort(key=lambda c: (c[0], c[1]))

    out = SupportSet()
    for _, _, attachment, units in candidates:
        name = _name(attachment)
        size = sum(len(text) for _, text in units)
        if size > per_doc_cap:
            out.limited.append(
                f"Verification limited: {name} exceeds the checkable size ({size:,} characters; the limit "
                f"is {per_doc_cap:,}). Claims from parts of it not used for this answer may show as unsupported.")
            continue
        if out.chars + size > total_cap:
            out.limited.append(
                f"Verification limited: the documents attached to this conversation exceed the checkable size "
                f"together (the limit is {total_cap:,} characters), so {name} was checked only against the parts "
                f"used for this answer. Claims from other parts of it may show as unsupported.")
            continue
        out.chars += size
        for index, (location, text) in enumerate(units):
            title = f"{name} · {location}" if location else name
            unit_id = f"att-{attachment.id}-support-{index}"
            out.evidence.append(Evidence(
                chunk_id=unit_id, document_id=str(attachment.id), title=title,
                source=f"Attachment: {name}", source_ref=title, source_date=None, score=0.0,
                text=text, filename=name, attachment_id=str(attachment.id), segment_id=unit_id,
            ))
    return out

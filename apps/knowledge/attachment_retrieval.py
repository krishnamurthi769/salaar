"""Multi-attachment segment retrieval and cross-document evidence synthesis.

Phase 3 implementation:
- Reads structured segments across multiple conversation attachments.
- Ranks segments by query relevance while preserving provenance (page, slide, sheet!range, section).
- Ensures balanced representation across files for comparative queries.
- Deduplicates repetitive segments and enforces token/word budgets to prevent context overflow.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable

from apps.conversations.models import ConversationAttachment
from apps.knowledge.retrieval import Evidence

_STOP_WORDS = {
    "a", "an", "the", "in", "on", "of", "to", "for", "with", "and", "or", "is",
    "are", "was", "were", "it", "at", "by", "from", "be", "this", "that", "these",
    "those", "what", "which", "who", "whom", "how", "when", "where", "why", "can",
    "could", "should", "would", "do", "does", "did", "have", "has", "had", "me", "my",
    "give", "tell", "show", "please", "about",
}

_COMPARISON_TERMS = {
    "compare", "comparison", "difference", "differences", "versus", "vs", "between",
    "contrast", "divergence", "discrepancy", "discrepancies", "conflict", "conflicts",
    "reconcile", "reconciliation", "variation",
}

_TOKEN_PATTERN = re.compile(r"[a-z0-9_]+")


def _tokenize(text: str) -> list[str]:
    return [
        t for t in _TOKEN_PATTERN.findall((text or "").lower())
        if len(t) > 1 and t not in _STOP_WORDS
    ]


def _format_location(seg: dict) -> str:
    """Extract a human location string from a segment dict."""
    if seg.get("method") == "vision_analysis" or seg.get("image_type"):
        img_type = seg.get("image_type") or "image"
        return f"visual {img_type}"
    if seg.get("page") is not None:
        return f"page {seg['page']}"
    if seg.get("slide") is not None:
        return f"slide {seg['slide']}"
    sheet = seg.get("sheet")
    cell_range = seg.get("cell_range")
    row = seg.get("row")
    if sheet and cell_range:
        return f"{sheet}!{cell_range}"
    if sheet and row:
        return f"{sheet} row {row}"
    if sheet:
        return str(sheet)
    if seg.get("section"):
        return str(seg["section"])
    return ""


_IMAGE_EXTS = ("png", "jpg", "jpeg", "webp", "gif", "bmp", "tiff", "heic")
_DOC_EXTS = ("pdf", "docx", "pptx", "xlsx", "csv")


def _file_type(filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in _IMAGE_EXTS:
        return "image"
    if ext in _DOC_EXTS:
        return ext
    return "text"


def _evidence_type(seg: dict) -> str:
    method = seg.get("method", "")
    if method == "vision_analysis" or seg.get("image_type"):
        return "visual"
    if method in ("pdf_ocr", "pdf_ocr_needed"):
        return "ocr"
    if method == "xlsx":
        return "cell"
    if method == "csv":
        return "row"
    if method == "pptx":
        return "slide"
    if method == "docx":
        return "section"
    return "text"


def _location_dict(seg: dict, fallback_label: str = "") -> dict:
    """Only the location fields the source genuinely has — never invented."""
    loc: dict = {}
    for key in ("page", "slide", "sheet", "cell_range", "row", "section"):
        value = seg.get(key)
        if value is not None:
            loc[key] = value
    label = _format_location(seg) or fallback_label
    if label:
        loc["label"] = label
    return loc


def _display_confidence(seg: dict):
    """Surface confidence only when it reflects a real measurement (OCR / vision). The 1.0
    default of deterministic digital extraction is not a measured score, so it stays null —
    no fabricated confidence."""
    method = seg.get("method", "")
    if method in ("pdf_ocr", "vision_analysis") or seg.get("image_type"):
        value = seg.get("confidence")
        return value if isinstance(value, (int, float)) else None
    return None


def _score_segment(query_tokens: list[str], seg_text: str, seg: dict) -> float:
    """Computes relevance score of a segment against query tokens."""
    if not query_tokens:
        return 0.1

    text_lower = seg_text.lower()
    text_tokens = set(_tokenize(seg_text))
    matches = sum(1 for q in query_tokens if q in text_tokens)

    if not matches:
        # Check substring match for short numbers or identifiers
        matches = sum(0.5 for q in query_tokens if q in text_lower)

    score = float(matches)

    # Boost for section/sheet matches
    section = (seg.get("section") or "").lower()
    sheet = (seg.get("sheet") or "").lower()
    for q in query_tokens:
        if q in section or q in sheet:
            score += 1.5

    # Boost if query mentions metrics and segment has currency/percentage
    if any(m in query_tokens for m in ("budget", "cost", "revenue", "financial", "inr", "price", "burn")):
        if any(c in text_lower for c in ("₹", "rs", "inr", "%", "lakh", "crore", "total", "margin")):
            score += 1.0

    return score


def retrieve_attachment_segments(
    attachments: Iterable[ConversationAttachment],
    query: str,
    *,
    top_k: int = 20,
    max_words_budget: int = 3500,
) -> list[Evidence]:
    """Retrieve and rank the most relevant structured segments across all attached files."""
    att_list = [
        a for a in attachments
        if not getattr(a, "is_image", False) or getattr(a, "segments", None)
    ]
    if not att_list:
        return []

    query_tokens = _tokenize(query)
    is_comparison = any(term in query_tokens for term in _COMPARISON_TERMS) or len(att_list) > 1

    # Collect segments per attachment
    scored_by_att: dict[str, list[dict]] = defaultdict(list)
    seen_texts_per_att: dict[str, set[str]] = defaultdict(set)

    for att in att_list:
        raw_segments = getattr(att, "segments", []) or []
        att_id = str(att.id)

        if raw_segments:
            for idx, seg in enumerate(raw_segments):
                text = (seg.get("text") or "").strip()
                if not text or len(text) < 3:
                    continue

                # Deduplicate identical lines within the same document
                text_hash = text.lower()
                if text_hash in seen_texts_per_att[att_id]:
                    continue
                seen_texts_per_att[att_id].add(text_hash)

                score = _score_segment(query_tokens, text, seg)
                scored_by_att[att_id].append({
                    "attachment": att,
                    "segment": seg,
                    "index": idx,
                    "text": text,
                    "score": score,
                    "location": _format_location(seg),
                })
        else:
            # Fallback for plain text or legacy rows with empty segments
            full_text = getattr(att, "extracted_text", "") or ""
            paragraphs = [p.strip() for p in full_text.split("\n\n") if p.strip()]
            for idx, p in enumerate(paragraphs or ([full_text] if full_text.strip() else [])):
                score = _score_segment(query_tokens, p, {})
                scored_by_att[att_id].append({
                    "attachment": att,
                    "segment": {},
                    "index": idx,
                    "text": p,
                    "score": score,
                    "location": f"part {idx + 1}" if len(paragraphs) > 1 else "",
                })

    # Sort candidates per attachment
    for att_id in scored_by_att:
        scored_by_att[att_id].sort(key=lambda item: item["score"], reverse=True)

    selected: list[dict] = []
    # If comparative or multi-document, interleave candidates to guarantee cross-file coverage
    if is_comparison and len(att_list) > 1:
        max_depth = max((len(items) for items in scored_by_att.values()), default=0)
        for d in range(max_depth):
            for att in att_list:
                items = scored_by_att.get(str(att.id), [])
                if d < len(items):
                    selected.append(items[d])
    else:
        # Standard flat ranking across all attachments
        all_candidates = [item for items in scored_by_att.values() for item in items]
        all_candidates.sort(key=lambda item: item["score"], reverse=True)
        selected = all_candidates

    # Enforce word/token budget and top_k
    evidence_list: list[Evidence] = []
    total_words = 0

    for item in selected:
        if len(evidence_list) >= top_k:
            break

        words = len(item["text"].split())
        if total_words + words > max_words_budget and evidence_list:
            # Budget exhausted; continue to allow smaller high-priority items or stop
            continue

        total_words += words
        att = item["attachment"]
        loc = item["location"]
        idx = item["index"]
        seg = item["segment"] or {}
        title_loc = f"{att.filename} · {loc}" if loc else att.filename
        segment_id = f"att-{att.id}-seg-{idx}"

        evidence_list.append(Evidence(
            chunk_id=segment_id,
            document_id=str(att.id),
            title=title_loc,
            source=f"Attachment: {att.filename}",
            source_ref=title_loc,
            source_date=None,
            score=round(item["score"], 3),
            text=item["text"],
            # --- Phase 5 enriched EvidenceRef (display only; provenance never invented) ---
            filename=att.filename,
            file_type=_file_type(att.filename),
            evidence_type=_evidence_type(seg),
            method=seg.get("method", ""),
            confidence=_display_confidence(seg),
            attachment_id=str(att.id),
            location=_location_dict(seg, fallback_label=loc),
            segment_id=segment_id,
        ))

    return evidence_list


def build_multi_document_context(evidence: list[Evidence], query: str = "") -> str:
    """The instructions for answering across the attached documents, and which files and places the excerpts are from.

    DEF-CC-037 (SIGN-18, Option A): the excerpts' TEXT is not repeated here. The same excerpts already reach the model
    once, numbered and citable, as COMPANY CONTEXT (framed as untrusted data); copying them into the directive sent
    every document to the model twice and put document text under "HOW TO ANSWER". Only names and locations are listed.
    """
    if not evidence:
        return ""

    grouped: dict[str, list[Evidence]] = defaultdict(list)
    for ev in evidence:
        grouped[ev.source].append(ev)

    lines: list[str] = [
        "### STRUCTURED EVIDENCE FROM ATTACHED DOCUMENTS:",
        "The founder attached the documents below. Their excerpts are in COMPANY CONTEXT above, numbered for "
        "citation; they are not repeated here. Reason across them with high fidelity.",
        "",
    ]

    for source_title, items in grouped.items():
        lines.append(f"#### {source_title}")
        places = [item.title for item in items if item.title]
        if places:
            lines.append("- Excerpts from: " + "; ".join(places))
        lines.append("")

    lines.extend([
        "---",
        "MULTI-DOCUMENT SYNTHESIS INSTRUCTIONS:",
        "1. GROUNDING: Attribute facts and numbers directly to the source file and specific location (e.g. Page, Sheet, Section).",
        "2. COMPARISON: If multiple documents present differing assumptions, costs, or projections, explicitly highlight differences and contradictions rather than silently harmonizing them.",
        "3. HONEST ATTRIBUTION: Distinguish between (a) facts explicitly stated in files, (b) calculated derivatives, and (c) external industry benchmarks.",
    ])

    return "\n".join(lines)

"""Semantic-ish chunking: paragraph first, sentence as the fallback unit, with overlap.

Overlap matters: a fact that straddles a boundary must be retrievable from either
side of it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_PARAGRAPH = re.compile(r"\n\s*\n")


@dataclass
class ChunkDraft:
    ordinal: int
    text: str


def _split_units(text: str) -> list[str]:
    """Paragraphs, further split into sentences when a paragraph is too long."""
    units: list[str] = []
    for paragraph in _PARAGRAPH.split(text):
        paragraph = " ".join(paragraph.split())
        if paragraph:
            units.append(paragraph)
    return units


def _split_sentences(unit: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_END.split(unit) if s.strip()]


def chunk_text(text: str, *, max_chars: int, overlap_chars: int) -> list[ChunkDraft]:
    """Return overlapping chunks no longer than `max_chars` (best effort)."""
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    units: list[str] = []
    for unit in _split_units(text):
        if len(unit) <= max_chars:
            units.append(unit)
        else:
            units.extend(_split_sentences(unit) or [unit])

    drafts: list[ChunkDraft] = []
    current = ""
    for unit in units:
        candidate = f"{current} {unit}".strip() if current else unit
        if current and len(candidate) > max_chars:
            drafts.append(ChunkDraft(ordinal=len(drafts), text=current))
            tail = current[-overlap_chars:] if overlap_chars > 0 else ""
            current = f"{tail} {unit}".strip() if tail else unit
        else:
            current = candidate
    if current:
        drafts.append(ChunkDraft(ordinal=len(drafts), text=current))
    return drafts

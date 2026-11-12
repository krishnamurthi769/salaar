"""Presentation-only association of answer claims to supporting evidence references.

This is a DISPLAY aid, not verification. It never changes — and never reads — the grounding
gate, the Critic, or any pass/fail decision. Its only job is to help a founder see which
uploaded evidence is *topically related* to each sentence of the answer, so they can inspect
the source. Every record is flagged ``association_only`` and nothing here is ever labelled
"verified".

Design points (Phase 5 Stage C):
  * One claim may link to several evidence references; one reference may support many claims.
  * Contradictory references are kept side by side (we link, we do not resolve conflicts).
  * A claim with no topically-relevant evidence is returned explicitly as ``unlinked``.
  * Works on the enriched EvidenceRef citations AND on legacy citations (filename/title only).
"""
from __future__ import annotations

import re

_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_TOKEN = re.compile(r"[a-z0-9]+")
_NUMBER = re.compile(r"\d[\d,]*\.?\d*%?")

_STOP = {
    "the", "a", "an", "and", "or", "of", "to", "for", "with", "in", "on", "is", "are",
    "was", "were", "be", "it", "this", "that", "these", "those", "your", "you", "we",
    "our", "as", "at", "by", "from", "has", "have", "had", "will", "can", "should",
}

#: Relevance floor — below this, a claim and a reference are treated as unrelated. This is a
#: topical-overlap threshold for display, deliberately distinct from (and unrelated to) the
#: grounding gate's support bar.
RELEVANCE_FLOOR = 0.18


def _tokens(text: str) -> set[str]:
    return {t for t in _TOKEN.findall((text or "").lower()) if len(t) > 2 and t not in _STOP}


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUMBER.findall(text or "")}


def _ref_text(ref: dict) -> str:
    # Enriched refs carry an excerpt; legacy ones may only have a title/source.
    return ref.get("excerpt") or ref.get("text") or ref.get("title") or ""


def associate(answer_text: str, evidence_refs: list[dict], *,
              floor: float = RELEVANCE_FLOOR) -> list[dict]:
    """Return a per-claim association list. Presentation only — not verification."""
    refs = evidence_refs or []
    claims = [c.strip() for c in _SENTENCE.split(answer_text or "") if len(c.strip()) > 12]

    results: list[dict] = []
    for ci, claim in enumerate(claims):
        claim_tokens = _tokens(claim)
        claim_numbers = _numbers(claim)
        linked: list[dict] = []
        for ref in refs:
            ref_tokens = _tokens(_ref_text(ref))
            if not claim_tokens or not ref_tokens:
                continue
            overlap = len(claim_tokens & ref_tokens) / len(claim_tokens)
            shares_numbers = bool(claim_numbers & _numbers(_ref_text(ref)))
            score = overlap + (0.4 if shares_numbers else 0.0)
            if score >= floor:
                linked.append({
                    "segment_id": ref.get("segment_id") or ref.get("source_ref"),
                    "filename": ref.get("filename") or ref.get("title"),
                    "location": (ref.get("location") or {}).get("label", ""),
                    "evidence_type": ref.get("evidence_type", ""),
                    "shares_numbers": shares_numbers,     # a hint; conflicting refs are kept
                    "relevance": round(score, 3),
                })
        linked.sort(key=lambda item: item["relevance"], reverse=True)
        results.append({
            "claim_index": ci,
            "claim": claim,
            "evidence": linked,
            "unlinked": not linked,
            "association_only": True,   # NOT a verification signal
        })
    return results

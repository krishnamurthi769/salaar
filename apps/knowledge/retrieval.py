"""Hybrid retrieval: vector + keyword, fused, reranked, freshness-labelled.

Order of operations is deliberate:
  1. authorise  — the candidate set is scoped to the owner and access scopes in the query
  2. retrieve   — dense and lexical search run over that authorised set only
  3. fuse       — reciprocal rank fusion
  4. rerank     — lexical overlap plus a freshness prior
  5. label      — every hit carries its source and source date, or is marked stale
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from django.conf import settings
from django.utils import timezone

from apps.knowledge.embeddings import get_embedder
from apps.knowledge.index import get_keyword_index, get_vector_index
from apps.knowledge.models import Chunk, Document

logger = logging.getLogger("salaar.knowledge")

_TOKEN = re.compile(r"[a-z0-9]+")
RRF_K = 60


@dataclass
class Evidence:
    chunk_id: str
    document_id: str
    title: str
    source: str
    source_ref: str
    source_date: datetime | None
    score: float
    text: str
    stale: bool = False
    # --- Phase 5: enriched EvidenceRef (additive; display/citation only) ---------
    # These never affect retrieval, grounding or verification — they exist so a citation
    # can be traced back to an exact source location. All optional and backward-compatible.
    filename: str = ""
    file_type: str = ""          # pdf|docx|pptx|xlsx|csv|image|text|web
    evidence_type: str = ""      # text|section|slide|cell|row|ocr|visual
    method: str = ""             # extraction method (pdf_text|pdf_ocr|xlsx|vision_analysis|…)
    confidence: float | None = None  # only when genuinely measured (OCR/vision), else None
    attachment_id: str = ""      # conversation attachment id, when the source is an upload
    location: dict | None = None  # structured {page|slide|sheet|cell_range|row|section|label}
    segment_id: str = ""         # stable id; defaults to chunk_id

    def _derived_filename(self) -> str:
        if self.source.startswith("Attachment: "):
            return self.source[len("Attachment: "):]
        return (self.title or "").split(" · ")[0]

    def citation(self) -> dict:
        """A display/persistence citation. Legacy keys are preserved verbatim; the enriched
        EvidenceRef fields are additive, so existing consumers keep working unchanged."""
        return {
            # --- legacy (kept operational) ---
            "document_id": self.document_id,
            "title": self.title,
            "source": self.source or self.title,
            "source_ref": self.source_ref,
            "as_of": self.source_date.date().isoformat() if self.source_date else None,
            # --- Phase 5 enriched EvidenceRef (additive, backward-compatible) ---
            "segment_id": self.segment_id or self.chunk_id,
            "attachment_id": self.attachment_id or None,
            "filename": self.filename or self._derived_filename(),
            "file_type": self.file_type,
            "evidence_type": self.evidence_type,
            "location": self.location or {},
            "excerpt": (self.text or "")[:400],
            "method": self.method,
            "confidence": self.confidence,
        }


@dataclass
class RetrievalResult:
    evidence: list[Evidence] = field(default_factory=list)
    as_of: datetime | None = None
    candidates: int = 0
    stale_count: int = 0

    @property
    def found(self) -> bool:
        return bool(self.evidence)


def _rrf(ranked_lists: list[list[tuple]]) -> dict:
    scores: dict = {}
    for ranked in ranked_lists:
        for rank, (chunk_id, _score) in enumerate(ranked, start=1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1.0 / (RRF_K + rank)
    return scores


def _lexical_overlap(query: str, text: str) -> float:
    query_terms = set(_TOKEN.findall(query.lower()))
    if not query_terms:
        return 0.0
    text_terms = set(_TOKEN.findall(text.lower()))
    return len(query_terms & text_terms) / len(query_terms)


def retrieve_statutory_evidence(query: str) -> list[Evidence]:
    """Retrieve authoritative statutory & regulatory grounding from gazetted Indian registries."""
    from apps.knowledge.statutory import STATUTORY_REGISTRY

    q_lower = (query or "").lower()
    matched: list[Evidence] = []

    is_food_or_kitchen = any(k in q_lower for k in ("kitchen", "food", "restaurant", "cafe", "cloud", "catering", "dining", "biryani"))
    is_hyderabad_or_telangana = any(k in q_lower for k in ("hyderabad", "telangana", "ghmc", "tsbpass", "secunderabad", "cyberabad"))
    is_ecommerce_aggregator = any(k in q_lower for k in ("swiggy", "zomato", "delivery", "aggregator", "platform", "online order"))

    for key, item in STATUTORY_REGISTRY.items():
        score = 0.0
        for kw in getattr(item, "keywords", []):
            if kw.lower() in q_lower:
                score += 0.35

        if key == "FSSAI_REGISTRATION" and (is_food_or_kitchen or "fssai" in q_lower or "license" in q_lower or "licence" in q_lower):
            score = max(score, 0.95)
        elif key == "GHMC_TRADE_LICENSE" and (is_hyderabad_or_telangana or "ghmc" in q_lower or "trade license" in q_lower):
            score = max(score, 0.90)
        elif key == "GST_ECOMMERCE_RESTAURANT" and (is_ecommerce_aggregator or "gst" in q_lower or "tax" in q_lower):
            score = max(score, 0.88)
        elif key == "TELANGANA_SHOPS_ACT" and (is_hyderabad_or_telangana or "labour" in q_lower or "shop" in q_lower):
            score = max(score, 0.82)
        elif key == "TELANGANA_FIRE_NOC" and (is_food_or_kitchen or "fire" in q_lower):
            score = max(score, 0.80)

        if score > 0.0:
            dt = None
            try:
                dt = datetime.fromisoformat(item.date_last_checked)
                if dt and timezone.is_naive(dt):
                    dt = timezone.make_aware(dt, timezone.get_current_timezone())
            except Exception:
                pass
            ev = Evidence(
                chunk_id=f"statutory-{item.key.lower()}",
                document_id=f"doc-{item.key.lower()}",
                title=f"{item.authority}: {item.statute_name}",
                source=f"{item.authority} ({item.official_source_url})",
                source_ref=item.official_source_url,
                source_date=dt,
                score=round(score, 4),
                text=(
                    f"Official Regulatory Record: {item.authority}\n"
                    f"Statute: {item.statute_name} | Provision: {item.section_or_rule}\n"
                    f"Official Portal / Reference: {item.official_source_url}\n"
                    f"Jurisdiction: {item.jurisdiction} (Effective: {item.effective_date}, Verified: {item.date_last_checked})\n"
                    f"Statutory Text: {item.statutory_text}\n"
                    f"Applicable Conditions: {item.applicable_conditions}\n"
                    f"Operational Guidance: {item.ai_interpretation}"
                ),
                stale=False,
            )
            matched.append(ev)

    matched.sort(key=lambda x: x.score, reverse=True)
    return matched


def retrieve(
    *,
    query: str,
    owner,
    scopes: tuple[str, ...] = ("company_private", "public"),
    top_k: int | None = None,
    candidates: int | None = None,
) -> RetrievalResult:
    top_k = top_k or settings.KNOWLEDGE_TOP_K
    candidates = candidates or settings.KNOWLEDGE_CANDIDATES

    statutory_evidence = retrieve_statutory_evidence(query)

    vector_index = get_vector_index()
    keyword_index = get_keyword_index()

    query_vector = get_embedder().embed([query])[0]
    dense = vector_index.search(query_vector, owner_id=owner.id, scopes=scopes, limit=candidates)
    lexical = keyword_index.search(query, owner_id=owner.id, scopes=scopes, limit=candidates)

    has_statutory_intent = any(kw in query.lower() for kw in (
        "statut", "regulat", "license", "licensing", "permit", "fssai", "gst", "compliance",
        "legal", "law", "act", "tsbpass", "ghmc", "authority", "statutory", "regulatory"
    ))
    fused = _rrf([dense, lexical])
    if not fused:
        if statutory_evidence and has_statutory_intent:
            selected_statutory = statutory_evidence[:top_k]
            dated = [
                timezone.make_aware(item.source_date, timezone.get_current_timezone())
                if timezone.is_naive(item.source_date) else item.source_date
                for item in selected_statutory if item.source_date
            ]
            logger.info("statutory evidence retrieved", extra={"event": "retrieval_statutory", "count": len(selected_statutory)})
            return RetrievalResult(
                evidence=selected_statutory,
                as_of=max(dated) if dated else None,
                candidates=len(statutory_evidence),
                stale_count=0,
            )
        logger.info("no evidence", extra={"event": "retrieval_empty"})
        return RetrievalResult()

    # Authorised candidates only, fetched once, then reranked in memory.
    chunks = {
        chunk.id: chunk
        for chunk in Chunk.objects.filter(
            id__in=list(fused), document__status=Document.Status.INDEXED
        )
        .select_related("document")
    }

    freshness_cutoff = timezone.now() - timedelta(days=settings.KNOWLEDGE_FRESHNESS_DAYS)
    ranked: list[Evidence] = []
    for chunk_id, fusion_score in fused.items():
        chunk = chunks.get(chunk_id)
        if chunk is None:
            continue
        document = chunk.document
        stale = bool(document.source_date and document.source_date < freshness_cutoff)
        score = (
            0.7 * fusion_score
            + 0.3 * _lexical_overlap(query, chunk.text)
            - (0.05 if stale else 0.0)
        )
        ranked.append(Evidence(
            chunk_id=str(chunk.id),
            document_id=str(document.id),
            title=document.title,
            source=document.source,
            source_ref=chunk.source_ref,
            source_date=document.source_date,
            score=round(score, 6),
            text=chunk.text,
            stale=stale,
        ))

    # Add relevant statutory authorities alongside company documents (prioritizing user documents)
    if statutory_evidence and has_statutory_intent:
        for s_ev in statutory_evidence:
            s_ev.score = min(s_ev.score, 0.65)
        ranked.extend(statutory_evidence)

    ranked.sort(key=lambda item: item.score, reverse=True)
    selected = ranked[:top_k]
    dated = [
        timezone.make_aware(item.source_date, timezone.get_current_timezone())
        if timezone.is_naive(item.source_date) else item.source_date
        for item in selected if item.source_date
    ]

    result = RetrievalResult(
        evidence=selected,
        as_of=max(dated) if dated else None,
        candidates=len(ranked),
        stale_count=sum(1 for item in selected if item.stale),
    )
    logger.info("retrieved", extra={
        "event": "retrieval", "selected": len(selected),
        "candidates": result.candidates, "stale": result.stale_count,
    })
    return result

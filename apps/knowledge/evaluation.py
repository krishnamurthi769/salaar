"""Retrieval evaluation: recall@k, precision@k and MRR over the golden set.

These metrics are deterministic, so they can gate CI. Answer-quality metrics
(faithfulness, relevance) arrive with the output guardrail in Phase 7.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from apps.knowledge.eval_data import CASES, CORPUS
from apps.knowledge.ingestion import ingest_document
from apps.knowledge.retrieval import retrieve

logger = logging.getLogger("salaar.evaluation")

# Targets are a regression gate, not a claim of quality. They are baselined against
# the deterministic fake embedder; re-baseline them when a real embedding model is
# configured, and never loosen one to make a failing run pass.
TARGETS = {"recall": 0.85, "precision_at_1": 0.85, "mrr": 0.75}


@dataclass
class CaseResult:
    query: str
    expected: list[str]
    retrieved: list[str]
    hit: bool
    reciprocal_rank: float


@dataclass
class EvalReport:
    k: int
    cases: list[CaseResult] = field(default_factory=list)

    @property
    def recall(self) -> float:
        if not self.cases:
            return 0.0
        return sum(1 for c in self.cases if c.hit) / len(self.cases)

    @property
    def precision_at_1(self) -> float:
        """Was the single best-ranked hit relevant? The well-defined precision here.

        Precision@k is capped at 1/k when a case has one relevant document, so it
        measures the case design rather than the retriever. Precision@1 does not.
        """
        if not self.cases:
            return 0.0
        return sum(
            1 for c in self.cases if c.retrieved and c.retrieved[0] in c.expected
        ) / len(self.cases)

    @property
    def precision(self) -> float:
        """Share of retrieved items that were relevant, averaged over cases (reported, not gated)."""
        if not self.cases:
            return 0.0
        scores = []
        for case in self.cases:
            if not case.retrieved:
                scores.append(0.0)
                continue
            hits = len(set(case.retrieved) & set(case.expected))
            scores.append(hits / len(case.retrieved))
        return sum(scores) / len(scores)

    @property
    def mrr(self) -> float:
        if not self.cases:
            return 0.0
        return sum(c.reciprocal_rank for c in self.cases) / len(self.cases)

    def as_dict(self) -> dict:
        return {
            "k": self.k,
            "recall": round(self.recall, 4),
            "precision_at_1": round(self.precision_at_1, 4),
            "precision_at_k": round(self.precision, 4),
            "mrr": round(self.mrr, 4),
            "targets": TARGETS,
            "passed": (
                self.recall >= TARGETS["recall"]
                and self.precision_at_1 >= TARGETS["precision_at_1"]
                and self.mrr >= TARGETS["mrr"]
            ),
        }


def seed_corpus(owner) -> list:
    from datetime import timedelta

    from django.utils import timezone

    now = timezone.now()
    documents = []
    for entry in CORPUS:
        documents.append(ingest_document(
            owner=owner,
            title=entry["title"],
            text=entry["text"],
            source=entry["source_ref"],
            source_date=now - timedelta(days=entry["age_days"]),
        ))
    return documents


def run_evaluation(owner, *, k: int = 3, seed: bool = True) -> EvalReport:
    if seed:
        seed_corpus(owner)

    report = EvalReport(k=k)
    for query, expected in CASES:
        result = retrieve(query=query, owner=owner, top_k=k)
        retrieved = [item.title for item in result.evidence]
        rank = 0
        for position, title in enumerate(retrieved, start=1):
            if title in expected:
                rank = position
                break
        report.cases.append(CaseResult(
            query=query,
            expected=list(expected),
            retrieved=retrieved,
            hit=rank > 0,
            reciprocal_rank=(1.0 / rank) if rank else 0.0,
        ))
    logger.info("evaluation complete", extra={"event": "evaluation", **report.as_dict()})
    return report

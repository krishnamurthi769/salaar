"""
Double-Blind Native Human Evaluation Infrastructure for SALAAR Indic Intelligence.

Enforces protocol:
1. Two independent native reviewers evaluate each model output blindly.
2. Reviewers assess:
   - intent_accuracy (0.0 - 1.0)
   - factual_accuracy (0.0 - 1.0)
   - naturalness (1 - 5)
   - regional_terms_preserved (0.0 - 1.0)
   - calculation_correctness (0.0 - 1.0)
   - task_usefulness (1 - 5)
3. Agreement check: If rating delta exceeds threshold (>1.5 on 5-pt scale or >0.3 on 1.0 scale),
   flag for senior adjudicator resolution.
4. Any case not yet completed by two blinded reviewers is strictly labeled
   PENDING_DOUBLE_BLIND_REVIEW.
"""

from __future__ import annotations

import dataclasses
from datetime import datetime, timezone
from typing import Dict, List, Optional


STATUS_PENDING = "PENDING_DOUBLE_BLIND_REVIEW"
STATUS_NEEDS_ADJUDICATION = "NEEDS_ADJUDICATION"
STATUS_ADJUDICATED = "ADJUDICATED"
STATUS_VERIFIED = "VERIFIED_DOUBLE_BLIND"


@dataclasses.dataclass(frozen=True)
class ReviewerAssessment:
    reviewer_id: str  # Blinded identifier (e.g., rev_hash_01)
    language_code: str  # e.g., te-IN, kn-IN
    intent_accuracy: float  # 0.0 - 1.0
    factual_accuracy: float  # 0.0 - 1.0
    naturalness: float  # 1.0 - 5.0
    regional_terms_preserved: float  # 0.0 - 1.0
    calculation_correctness: float  # 0.0 - 1.0
    task_usefulness: float  # 1.0 - 5.0
    feedback_notes: str = ""
    timestamp: str = dataclasses.field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def validate(self) -> None:
        if not (0.0 <= self.intent_accuracy <= 1.0):
            raise ValueError(f"intent_accuracy out of range: {self.intent_accuracy}")
        if not (0.0 <= self.factual_accuracy <= 1.0):
            raise ValueError(f"factual_accuracy out of range: {self.factual_accuracy}")
        if not (1.0 <= self.naturalness <= 5.0):
            raise ValueError(f"naturalness out of range: {self.naturalness}")
        if not (0.0 <= self.regional_terms_preserved <= 1.0):
            raise ValueError(f"regional_terms_preserved out of range: {self.regional_terms_preserved}")
        if not (0.0 <= self.calculation_correctness <= 1.0):
            raise ValueError(f"calculation_correctness out of range: {self.calculation_correctness}")
        if not (1.0 <= self.task_usefulness <= 5.0):
            raise ValueError(f"task_usefulness out of range: {self.task_usefulness}")


class DoubleBlindCaseEvaluator:
    """Manages double-blind review records and adjudication workflow."""

    def __init__(self, case_id: str, scenario_title: str, language_code: str):
        self.case_id = case_id
        self.scenario_title = scenario_title
        self.language_code = language_code
        self.review_a: Optional[ReviewerAssessment] = None
        self.review_b: Optional[ReviewerAssessment] = None
        self.adjudicator_review: Optional[ReviewerAssessment] = None

    def add_review(self, assessment: ReviewerAssessment) -> None:
        assessment.validate()
        if self.review_a is None:
            self.review_a = assessment
        elif self.review_b is None:
            if assessment.reviewer_id == self.review_a.reviewer_id:
                raise ValueError("Reviewer B cannot be the same individual as Reviewer A.")
            self.review_b = assessment
        else:
            raise ValueError("Case already has both blind reviews. Submit as adjudication if needed.")

    def add_adjudication(self, assessment: ReviewerAssessment) -> None:
        assessment.validate()
        if self.get_status() != STATUS_NEEDS_ADJUDICATION:
            raise ValueError("Adjudication only permitted when agreement delta exceeds threshold.")
        self.adjudicator_review = assessment

    def get_status(self) -> str:
        if self.review_a is None or self.review_b is None:
            return STATUS_PENDING

        if self.adjudicator_review is not None:
            return STATUS_ADJUDICATED

        # Check deltas
        naturalness_delta = abs(self.review_a.naturalness - self.review_b.naturalness)
        usefulness_delta = abs(self.review_a.task_usefulness - self.review_b.task_usefulness)
        intent_delta = abs(self.review_a.intent_accuracy - self.review_b.intent_accuracy)
        factual_delta = abs(self.review_a.factual_accuracy - self.review_b.factual_accuracy)

        if naturalness_delta > 1.5 or usefulness_delta > 1.5 or intent_delta > 0.3 or factual_delta > 0.3:
            return STATUS_NEEDS_ADJUDICATION

        return STATUS_VERIFIED

    def get_consensus_scores(self) -> Dict[str, Optional[float]]:
        status = self.get_status()
        if status == STATUS_PENDING:
            return {
                "status": STATUS_PENDING,
                "intent_accuracy": None,
                "factual_accuracy": None,
                "naturalness": None,
                "regional_terms_preserved": None,
                "calculation_correctness": None,
                "task_usefulness": None,
            }

        if status == STATUS_ADJUDICATED and self.adjudicator_review:
            # Senior adjudicator resolution overrides
            target = self.adjudicator_review
            return {
                "status": STATUS_ADJUDICATED,
                "intent_accuracy": target.intent_accuracy,
                "factual_accuracy": target.factual_accuracy,
                "naturalness": target.naturalness,
                "regional_terms_preserved": target.regional_terms_preserved,
                "calculation_correctness": target.calculation_correctness,
                "task_usefulness": target.task_usefulness,
            }

        if status == STATUS_NEEDS_ADJUDICATION:
            return {
                "status": STATUS_NEEDS_ADJUDICATION,
                "intent_accuracy": None,
                "factual_accuracy": None,
                "naturalness": None,
                "regional_terms_preserved": None,
                "calculation_correctness": None,
                "task_usefulness": None,
            }

        # STATUS_VERIFIED: Average of Review A and Review B
        assert self.review_a is not None and self.review_b is not None
        return {
            "status": STATUS_VERIFIED,
            "intent_accuracy": round((self.review_a.intent_accuracy + self.review_b.intent_accuracy) / 2.0, 3),
            "factual_accuracy": round((self.review_a.factual_accuracy + self.review_b.factual_accuracy) / 2.0, 3),
            "naturalness": round((self.review_a.naturalness + self.review_b.naturalness) / 2.0, 2),
            "regional_terms_preserved": round((self.review_a.regional_terms_preserved + self.review_b.regional_terms_preserved) / 2.0, 3),
            "calculation_correctness": round((self.review_a.calculation_correctness + self.review_b.calculation_correctness) / 2.0, 3),
            "task_usefulness": round((self.review_a.task_usefulness + self.review_b.task_usefulness) / 2.0, 2),
        }

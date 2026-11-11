"""Answer-quality evaluation.

Retrieval quality is measured in `apps/knowledge`. This measures the answer: is
each factual sentence supported by the evidence, and does the source it cites
actually support it?

The cases are labelled, so the harness measures the *detector* — precision and
recall of unsupported-claim detection — rather than trusting a model to grade
itself.

`verify()` is called without `given_figures` or `plan_figures` (DEF-CC-022). That is
the correct input here, not a stricter path: these cases have no founder question
and no plan, so there is nothing for Allowances A or C to accept. The cases under
"DEF-CC-022" measure the rules that stop an opening phrase, a heading, a tier tag or
a table row from exempting a figure.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from apps.guardrails.output import verify

logger = logging.getLogger("salaar.evaluation")

# Targets are a regression gate, baselined against the deterministic checker.
TARGETS = {"precision": 0.80, "recall": 0.80, "citation_accuracy": 0.80}


class Source:
    """A minimal stand-in for a retrieved chunk."""

    def __init__(self, title: str, text: str) -> None:
        self.title = title
        self.text = text


EV = Source(
    "Hyderabad EV service market",
    "Demand for electric vehicle servicing in Hyderabad is rising. Seven operators serve the "
    "city and six of them sell vehicles rather than service. Trained technicians are scarce.",
)
FOOD = Source(
    "Food delivery unit economics",
    "A cloud kitchen spends thirty percent of revenue on delivery and packaging and twenty five "
    "percent on ingredients. Average order value in tier two cities is between 180 and 260 rupees.",
)

# A misquote of a number that *does* appear elsewhere in the source ("five percent"
# against "twenty five percent") shares both its wording and its quantity, so a
# deterministic checker cannot catch it. It is kept in the set on purpose: the
# target below is set with this limitation priced in, and the case is named here so
# nobody mistakes recall < 1.0 for a bug.
KNOWN_LIMITATIONS = {
    "Ingredients account for five percent of revenue.",
}

# (answer, evidence, sentences that should be judged UNSUPPORTED)
CASES: list[tuple[str, list, int]] = [
    ("Seven operators serve the city and six sell vehicles rather than service.", [EV], 0),
    ("Demand for electric vehicle servicing in Hyderabad is rising.", [EV], 0),
    ("A cloud kitchen spends thirty percent of revenue on delivery and packaging.", [FOOD], 0),
    ("Trained technicians are scarce in Hyderabad.", [EV], 0),
    ("Average order value is between 180 and 260 rupees.", [FOOD], 0),
    ("The market will grow 240 percent next year.", [EV], 1),
    ("Delivery costs are forty five percent of revenue.", [FOOD], 1),
    ("There are nineteen competitors in the city.", [EV], 1),
    ("Ingredients account for five percent of revenue.", [FOOD], 1),  # known limitation
    ("Trained technicians cost 90000 rupees a month.", [EV], 1),
    ("Demand is rising and seven operators serve the city, so the gap is wide.", [EV], 0),
    # DEF-CC-022: none of these forms may exempt a figure the evidence does not hold.
    ("Note that delivery costs are forty five percent of revenue.", [FOOD], 1),
    ("For example, average order value is between 400 and 500 rupees.", [FOOD], 1),
    ("## Delivery costs are 45% of revenue", [FOOD], 1),
    ("A cloud kitchen spends forty five percent of revenue on delivery and packaging [ASSUMPTION].",
     [FOOD], 1),
    ("| Delivery and packaging share of revenue | 45% |", [FOOD], 1),
    # ...and these must stay unflagged: an off-topic assumption, and a table row the source supports.
    ("Electric vehicle technicians in Hyderabad earn 30,000 rupees a month [ASSUMPTION].", [FOOD], 0),
    ("| A cloud kitchen spends on delivery and packaging | thirty percent of revenue |", [FOOD], 0),
]


@dataclass
class EvalReport:
    cases: int = 0
    true_positives: int = 0
    false_positives: int = 0
    false_negatives: int = 0
    citation_checks: int = 0
    citation_correct: int = 0
    details: list[dict] = field(default_factory=list)

    @property
    def precision(self) -> float:
        denominator = self.true_positives + self.false_positives
        return self.true_positives / denominator if denominator else 1.0

    @property
    def recall(self) -> float:
        denominator = self.true_positives + self.false_negatives
        return self.true_positives / denominator if denominator else 1.0

    @property
    def citation_accuracy(self) -> float:
        return self.citation_correct / self.citation_checks if self.citation_checks else 1.0

    def as_dict(self) -> dict:
        return {
            "cases": self.cases,
            "precision": round(self.precision, 4),
            "recall": round(self.recall, 4),
            "citation_accuracy": round(self.citation_accuracy, 4),
            "targets": TARGETS,
            "known_limitations": sorted(KNOWN_LIMITATIONS),
            "passed": (
                self.precision >= TARGETS["precision"]
                and self.recall >= TARGETS["recall"]
                and self.citation_accuracy >= TARGETS["citation_accuracy"]
            ),
        }


def run_evaluation() -> EvalReport:
    report = EvalReport()
    for answer, evidence, expected_unsupported in CASES:
        verdict = verify(answer, evidence=evidence)
        predicted = len(verdict.unsupported)
        report.cases += 1
        if expected_unsupported and predicted:
            report.true_positives += 1
        elif expected_unsupported and not predicted:
            report.false_negatives += 1
        elif not expected_unsupported and predicted:
            report.false_positives += 1
        report.details.append({
            "answer": answer[:90],
            "expected_unsupported": expected_unsupported,
            "predicted_unsupported": predicted,
            "faithfulness": round(verdict.faithfulness, 3),
        })
        if verdict.checked:
            report.citation_checks += 1
            if verdict.citation_precision == 1.0:
                report.citation_correct += 1
    logger.info("answer evaluation", extra={"event": "answer_evaluation", **report.as_dict()})
    return report

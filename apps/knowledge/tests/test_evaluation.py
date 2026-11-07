"""The Phase 3 exit criterion, first half: retrieval recall/precision targets are met."""
import pytest

from apps.knowledge.evaluation import TARGETS, run_evaluation


@pytest.mark.django_db
def test_retrieval_meets_its_targets_on_the_golden_set(user):
    report = run_evaluation(user, k=3)
    summary = report.as_dict()
    assert summary["recall"] >= TARGETS["recall"], summary
    assert summary["precision_at_1"] >= TARGETS["precision_at_1"], summary
    assert summary["mrr"] >= TARGETS["mrr"], summary
    assert summary["passed"] is True
    # Reported for information: precision@k is bounded by the case design (one
    # relevant document per query), so it is not a gate.
    assert summary["precision_at_k"] > 0


@pytest.mark.django_db
def test_every_case_reports_its_retrieval(user):
    report = run_evaluation(user, k=3)
    assert len(report.cases) >= 8
    assert all(case.retrieved for case in report.cases)

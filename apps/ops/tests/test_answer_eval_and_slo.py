"""The Phase 7 exit criteria: the evaluation passes, and the load test meets the SLO."""
import pytest
from django.core.management import call_command

from apps.ops.answer_eval import TARGETS, run_evaluation


def test_the_answer_evaluation_meets_its_targets():
    report = run_evaluation()
    summary = report.as_dict()
    assert summary["precision"] >= TARGETS["precision"], summary
    assert summary["recall"] >= TARGETS["recall"], summary
    assert summary["citation_accuracy"] >= TARGETS["citation_accuracy"], summary
    assert summary["passed"] is True


@pytest.mark.django_db
def test_the_load_harness_meets_the_slo(capsys):
    """A small run: the harness itself must be correct, and the pipeline must hold up."""
    call_command("loadtest", requests=24, concurrency=4)
    output = capsys.readouterr().out
    assert "PASS" in output
    assert "error rate    0.0000" in output

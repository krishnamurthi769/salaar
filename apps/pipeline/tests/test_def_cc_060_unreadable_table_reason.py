"""DEF-CC-060 (SIGN-47, CC_TABLE_CHECK_SPEC.md T3): a plan held back only because a table could not be read says so.

Before: every financial ERROR from the Critic was reported as "the figures contradict each other", including a budget
table the checker could not read, where nothing was compared. Now, when the ONLY financial findings are an unreadable
or cut-off table, the founder reads that a budget table could not be read, so its figures could not be checked. Any
real arithmetic finding keeps the old words. Explains a block; never decides one. Fake verify/Critic only; no LLM.
"""
from types import SimpleNamespace

import pytest

from apps.pipeline.tests.test_def_cc_030_block_reason import _critic, _run, _verdict

PLAIN = ("SALAAR held this answer back because a budget table in it could not be read, so its figures could not be "
         "checked.")


def _f(issue, dimension="financial", severity="ERROR"):
    return SimpleNamespace(dimension=dimension, severity=severity, issue=issue, detail="test")


@pytest.mark.django_db
@pytest.mark.parametrize("issues", [["MALFORMED_JSON_TABLE"], ["TRUNCATED_MARKDOWN_TABLE"],
                                    ["MALFORMED_JSON_TABLE", "TRUNCATED_MARKDOWN_TABLE"]])
def test_an_unreadable_table_block_says_so(monkeypatch, issues):
    warning, stored = _run(monkeypatch, _verdict(status="PASS", unsupported=0), _critic(False, [_f(i) for i in issues]),
                           f"t3-{len(issues)}-{issues[0][:4]}")
    assert warning["reasons"] == ["unreadable_table"] and warning["reason"] == "unreadable_table"
    assert warning["message"] == PLAIN
    for text in (warning["message"], stored):
        assert "contradict" not in text and "MALFORMED" not in text and "JSON" not in text
    assert stored.startswith("[DELIVERABLE BLOCKED") and PLAIN in stored


@pytest.mark.django_db
def test_a_real_arithmetic_finding_keeps_the_old_words(monkeypatch):
    critic = _critic(False, [_f("MALFORMED_JSON_TABLE"), _f("BUDGET_SUM_RECONCILIATION")])
    warning, _ = _run(monkeypatch, _verdict(status="PASS", unsupported=0), critic, "t3-mixed")
    assert warning["reason"] == "mathematical_contradiction"
    assert "2 financial check(s) failed" in warning["message"] and "contradict each other" in warning["message"]


@pytest.mark.django_db
def test_a_warning_level_table_finding_does_not_change_the_reason(monkeypatch):
    critic = _critic(False, [_f("MALFORMED_JSON_TABLE", severity="WARNING"), _f("geography-check", "geography")])
    warning, _ = _run(monkeypatch, _verdict(status="PASS", unsupported=0), critic, "t3-warn")
    assert warning["reason"] == "invariant_violation"

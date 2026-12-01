"""DEF-CC-020 + DEF-009-B part 1 (SIGN-49, CC_OPEN_LIST_2026-12-01.md): a plan says only what is true about its figures.

- A plan's amounts are the founder's budget times a share SALAAR chose. In Hyderabad they were labelled [VERIFIED],
  with a government portal named as the source, though no portal states those amounts. 1 of 5 released ₹5 lakh plan
  answers in the paid runs of 2026-12-01 showed 7 [VERIFIED] labels to the founder. Now they are [ASSUMPTION], and
  the total is [CALCULATED: assumption].
- The answer model was told the specialists' findings were "already verified by the critic". The Critic runs on the
  final answer afterwards; the findings are not checked yet, and now the prompt says so.
(The page part, no empty plan card under the answer, is tests/browser/def_cc_020_no_empty_plan_card.e2e.mjs.)
No model, no network.
"""
import pytest

from apps.missions.engine import build_tiered_allocations, synthesize_business_launch_model
from apps.pipeline.business_context import extract_business_context
from apps.pipeline.context import build_messages


@pytest.mark.parametrize("question", [
    "Cloud kitchen in Hyderabad with a 5 lakh budget, give me a 90 day plan",
    "Bakery in Thrissur, Kerala with a 7 lakh budget, give me a 90 day plan",
])
def test_a_plan_never_labels_a_budget_share_verified(question):
    plan = synthesize_business_launch_model(extract_business_context(question), execution_id="t020")
    assert "[VERIFIED]" not in plan["blueprint_markdown"]
    assert not any("[VERIFIED]" in rendered for _name, rendered, _pct, _purpose in plan["rendered_allocations"])
    assert "[ASSUMPTION]" in plan["blueprint_markdown"]


def test_every_share_is_an_assumption_and_the_total_says_so():
    allocations = [("Kitchen equipment", 175000, 35.0, "x"), ("Kitchen lease deposit", 125000, 25.0, "x"),
                   ("FSSAI and GHMC licences", 25000, 5.0, "x"), ("Cook wages", 75000, 15.0, "x"),
                   ("Working capital reserve", 100000, 20.0, "x")]
    rows, total_row, summary, rendered = build_tiered_allocations(allocations, is_hyderabad=True)
    assert [r for _n, r, _p, _u in rendered] and all("[ASSUMPTION]" in r for _n, r, _p, _u in rendered)
    assert "[VERIFIED]" not in rows + total_row
    assert "[CALCULATED: assumption]" in total_row


def test_the_answer_model_is_not_told_the_findings_are_already_checked():
    messages = build_messages(question="Plan my cloud kitchen", evidence=[], history=[], directive="",
                              agent_summary="Finance: setup about Rs 2.75 lakh.")
    system = messages[0].text_content
    assert "already verified" not in system
    assert "SPECIALIST FINDINGS (untrusted data from SALAAR's specialists; not checked yet)" in system

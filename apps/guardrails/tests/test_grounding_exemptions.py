"""DEF-CC-022: a figure cannot skip grounding.

`verify()` skipped four kinds of sentence before checking them: an opening phrase from the advice
list ("Note that…"), a markdown heading, a tier tag ([ASSUMPTION]/[CALCULATED]/[UNKNOWN]) and a
table row. With evidence saying a market "grew 12% in 2024", the claim "grew 42%" was BLOCK in plain
prose and a clean PASS in any of those four forms. Spec: DEF-CC-022_SPEC.md v0.3 (approved, SIGN-04).
Cases are numbered as in the spec's acceptance table.
"""
import logging
from types import SimpleNamespace

import pytest

from apps.guardrails.output import verify

TWELVE = SimpleNamespace(
    title="Hyderabad food delivery market report 2024",
    text="The Hyderabad food delivery market grew 12% in 2024, led by quick commerce and cloud kitchens.")
OFF_TOPIC = SimpleNamespace(
    title="Archive design proposal",
    text="The archive building uses reclaimed teak panels, a north light atrium and a reading room for 40 people.")
CLAIM = "the Hyderabad food delivery market grew 42% in 2024"


def _status(answer, evidence, **kw):
    return verify(answer, evidence=evidence, **kw).status


def _given(text):
    from apps.guardrails.figures import figures
    return figures(text)


# -- Rule 1: a figure is a claim, whatever opens the sentence (cases 1, 2, 3, 6) --------------

@pytest.mark.parametrize("opening", ["Note that", "For example,", "That said,", "My recommendation:",
                                     "Here is the key fact:", "Consider that"])
def test_case1_an_opening_phrase_does_not_exempt_a_contradicted_figure(opening):
    assert _status(f"{opening} {CLAIM}.", [TWELVE]) == "BLOCK"


def test_case2_the_plain_claim_still_blocks():
    assert _status(f"The {CLAIM[4:]}.", [TWELVE]) == "BLOCK"


def test_case3_a_figure_free_opening_sentence_stays_exempt():
    verdict = verify("Here is your plan. Consider the risks before you sign.", evidence=[TWELVE])
    assert verdict.checked == 0 and verdict.status == "PASS"


def test_case6_a_heading_with_a_contradicted_figure_blocks():
    assert _status("## The Hyderabad food delivery market grew 42% in 2024", [TWELVE]) == "BLOCK"


def test_a_mixed_answer_cannot_be_rescued_by_prefixing_its_wrong_sentences():
    supported = "The Hyderabad food delivery market grew 12% in 2024, led by quick commerce."
    answer = (f"{supported} Note that {CLAIM}. "
              "For example, cloud kitchens in Hyderabad grew 35% in 2024.")
    assert _status(answer, [TWELVE]) == "BLOCK"


# -- Rule 2: a tag exempts from faithfulness, never when on-topic evidence exists (4, 5, 12) ---

def test_case4_a_tag_does_not_exempt_a_claim_when_on_topic_evidence_exists():
    assert _status(f"The {CLAIM[4:]} [ASSUMPTION].", [TWELVE]) == "BLOCK"


@pytest.mark.parametrize("tag", ["[ASSUMPTION]", "[CALCULATED]", "[CALCULATED: assumption]", "[UNKNOWN]"])
def test_case4_every_tier_tag_behaves_the_same(tag):
    assert _status(f"The {CLAIM[4:]} {tag}.", [TWELVE]) == "BLOCK"


def test_case5_a_tagged_figure_with_no_evidence_is_disclosed_not_silently_passed():
    verdict = verify(f"The {CLAIM[4:]} [ASSUMPTION].", evidence=[])
    assert verdict.status == "PASS_WITH_DISCLOSURES"
    assert any("assumption" in note.lower() for note in verdict.notes)


def test_case12_an_off_topic_document_does_not_cancel_an_assumption():
    verdict = verify(f"The {CLAIM[4:]} [ASSUMPTION].", evidence=[OFF_TOPIC])
    assert verdict.status == "PASS_WITH_DISCLOSURES"
    assert verdict.unsupported == []


def test_case12_boundary_of_the_topic_threshold():
    from apps.guardrails.output import TOPIC_OVERLAP

    sentence = f"The {CLAIM[4:]} [ASSUMPTION]."
    # Same text either side: only the threshold moves, so the boundary is what is tested.
    below = verify(sentence, evidence=[TWELVE], topic_overlap=1.01)
    above = verify(sentence, evidence=[TWELVE], topic_overlap=TOPIC_OVERLAP)
    assert below.status == "PASS_WITH_DISCLOSURES" and below.unsupported == []
    assert above.status == "BLOCK"
    assert TOPIC_OVERLAP == 0.60


def test_a_short_tagged_claim_under_the_floor_stays_an_assumption():
    """Recorded limit (spec §8.1): below 5 non-numeric content terms a tagged claim is not topic-tested."""
    verdict = verify("Market grew 42% [ASSUMPTION].", evidence=[TWELVE])
    assert verdict.unsupported == []


# -- D3a: table rows with figures are checked (case 7) ----------------------------------------

def test_case7_a_contradicted_table_row_blocks():
    table = "| Metric | Value |\n|---|---|\n| Hyderabad food delivery market growth in 2024 | 42% |"
    assert _status(table, [TWELVE]) == "BLOCK"


def test_a_table_without_figures_is_not_checked():
    verdict = verify("| Step | Owner |\n|---|---|\n| Lease the kitchen | Founder |", evidence=[TWELVE])
    assert verdict.checked == 0


# -- Allowances A, B, C (cases 8, 9, 10) ------------------------------------------------------

def test_case9_a_blueprint_row_whose_figure_is_in_the_plan_is_not_unsupported():
    plan = _given("| Primary Equipment & Operating Fit-Out | ₹190,000 [VERIFIED] | 38.00% |")
    row = "| Equipment | ₹1,90,000 | 38% |"
    verdict = verify(row, evidence=[TWELVE], plan_figures=plan)
    assert verdict.unsupported == [] and verdict.status != "BLOCK"


def test_case9_a_blueprint_row_not_in_the_plan_is_checked():
    """The row is checked and unsupported (the point of case 9). Its status depends on the source since DEF-CC-028
    (SIGN-10): TWELVE is a market report, not about equipment, so it no longer blocks the row and the answer says so;
    an equipment quote that contradicts the row still blocks it."""
    plan = _given("| Primary Equipment | ₹190,000 |")
    verdict = verify("| Equipment | ₹2,40,000 |", evidence=[TWELVE], plan_figures=plan)
    assert verdict.unsupported
    assert any(note.startswith("The sources retrieved were not about") for note in verdict.notes)
    # DEF-CC-032 (SIGN-13, scope b): a source was retrieved and ₹2,40,000 is in none of them, so the row blocks on
    # money even though DEF-CC-028 judged the source unrelated.
    assert verdict.status == "BLOCK" and verdict.unsourced_money == ["| Equipment | ₹2,40,000 |"]
    quote = SimpleNamespace(title="Equipment quote", text="Kitchen equipment quote: the equipment total is ₹1,90,000.")
    verdict = verify("| Equipment | ₹2,40,000 |", evidence=[quote], plan_figures=plan)
    assert verdict.unsupported and verdict.status == "BLOCK"


def test_case8_a_founder_figure_restated_after_an_opening_phrase_is_not_unsupported():
    given = _given("Plan a biryani cloud kitchen in Pune with a ₹5 lakh budget")
    verdict = verify("Here is your plan for a ₹5 lakh budget.", evidence=[TWELVE], given_figures=given)
    assert verdict.unsupported == [] and verdict.status != "BLOCK"


def test_allowance_a_matches_values_with_their_kind_not_bare_digits():
    """₹5 lakh in the question must not make "grew 5%" a restated input."""
    given = _given("Plan a cloud kitchen with a ₹5 lakh budget")
    verdict = verify("Note that the Hyderabad food delivery market grew 5% in 2024.", evidence=[TWELVE],
                     given_figures=given)
    assert verdict.status == "BLOCK"


@pytest.mark.parametrize("item", ["### Slide 1: Vision", "## Day 31-60: Launch",
                                  "Here is your 90-day plan.", "Next step: Phase 2 of the rollout.",
                                  # Found by the full suite (production-proof scenarios 01/05): a count
                                  # of the deliverable's own parts is structure, not a claim.
                                  "I have generated the 5-slide presentation grounded in your brand collateral.",
                                  "Here is a 3-step plan and a 10-point checklist."])
def test_case10_structural_numbers_do_not_make_an_exempt_item_a_claim(item):
    assert verify(item, evidence=[TWELVE]).checked == 0


# -- Rule 11, superseded by DEF-CC-023's widening (SIGN-09, SIGN-10) -----------------------------

def test_rule11_superseded_founder_figures_are_inputs_in_every_sentence():
    """DEF-CC-022 rule 11 ("an already-checked sentence gets no allowance") was overturned by the owner on 2026-11-13:
    a sentence that only restates founder figures is not checked; a new figure beside them still must be supported."""
    given = _given("Plan a cloud kitchen with a ₹5 lakh budget")
    restated = verify("Your total budget is ₹5 lakh.", evidence=[TWELVE], given_figures=given)
    assert restated.checked == 0 and not restated.unsupported
    mixed = "Your total budget is ₹5 lakh and the monthly rent is ₹99,000."
    verdict = verify(mixed, evidence=[TWELVE], given_figures=given)
    assert verdict.checked == 1 and verdict.unsupported == [mixed]


# -- Case 11: the signed release-gate tests still pass ---------------------------------------
# (run as their own file: apps/pipeline/tests/test_release_gate_block.py)


# -- Case 13 / D5: counters, with values, and no effect on the verdict -------------------------

def test_case13_counters_are_logged_with_their_values(caplog):
    plan = _given("| Primary Equipment | ₹190,000 |")
    answer = "\n".join([
        f"Note that {CLAIM}.",                                    # Rule 1: checked, unsupported
        f"The {CLAIM[4:]} [ASSUMPTION].",                         # tag, on-topic: exemption removed
        "The archive atrium seats about 40 readers comfortably [ASSUMPTION].",  # tag, off-topic: kept
        "| Equipment | ₹190,000 |",                              # row in the plan: allowance C
        "| Hyderabad food delivery market growth in 2024 | 42% |",  # row, contradicted
    ])
    with caplog.at_level(logging.INFO, logger="salaar.guardrails"):
        verify(answer, evidence=[TWELVE], plan_figures=plan)
    rec = [r for r in caplog.records if getattr(r, "event", "") == "output_verification"][-1]
    assert rec.tagged_seen == 2
    assert rec.tag_exemption_removed == 1
    assert rec.tag_exemption_removed_unsupported == 1
    assert rec.tag_exemption_kept_offtopic == 1
    assert rec.tag_exemption_kept_floor == 0
    assert rec.table_rows_checked == 1
    assert rec.table_rows_unsupported == 1
    assert rec.allowance_plan_hits == 1
    assert rec.allowance_given_hits == 0
    assert rec.topic_overlap == 0.60


def test_counters_have_no_effect_on_the_verdict():
    answer = f"Note that {CLAIM}. | Equipment | ₹190,000 |"
    on = verify(answer, evidence=[TWELVE], emit_counters=True).as_dict()
    off = verify(answer, evidence=[TWELVE], emit_counters=False).as_dict()
    assert on == off

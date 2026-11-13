"""DEF-CC-032 (DEF-CC-032_SPEC.md v0.2; SIGN-13): a money figure in no source blocks the answer.

Before: an unsupported sentence only lowered the faithfulness ratio, so "Total monthly outlay: ₹20,500" (computed by
the model, in no source) was released at 6/9 as verified, and ₹25,500 or ₹2,05,000 passed identically.
Now, when at least one source was retrieved (scope b), an unsupported sentence's money figure must be a founder or
plan figure, stated in a source, or a shown derivation from sourced figures (+, -, x by a plain number). Otherwise
the answer BLOCKs. With no sources, a ₹ figure gets an explicit disclosure. [CALCULATED] money must show its working;
[ASSUMPTION]/[UNKNOWN] money is a KNOWN HOLE, pinned here. Tighten only (governance rule 12).
"""
import random

import pytest

from apps.guardrails import output as O
from apps.guardrails.figures import figures
from apps.guardrails.output import verify
from apps.knowledge.retrieval import Evidence

NOTE_MONEY = "appears in no source and is not worked out from sourced figures"
NOTE_NO_SOURCES = "Figures in this answer are not verified against any document"


def _ev(text, title):
    return Evidence(chunk_id=title, document_id="d", title=title, source="", source_ref="", source_date=None,
                    score=1.0, text=text)


LEASE = [_ev("Rent: Rs 18,000 per month, payable by the 5th of each month.", "lease.pdf · page 2"),
         _ev("Maintenance: Rs 2,500 per month, charged separately from the rent.", "lease.pdf · page 3")]
RENT = "The monthly rent is ₹18,000, payable by the 5th of each month."


def _money_note(v):
    return any(NOTE_MONEY in n for n in v.notes)


def test_a_total_with_its_arithmetic_written_out_passes_the_money_rule():
    answer = f"{RENT} Total monthly outlay is ₹20,500 (₹18,000 rent + ₹2,500 maintenance)."
    v = verify(answer, evidence=LEASE, emit_counters=False)
    assert not _money_note(v) and v.unsourced_money == [] and v.status != "BLOCK"


@pytest.mark.parametrize("total", [
    "Total monthly outlay is ₹20,500.",                                    # bare total
    "Total monthly outlay is ₹25,500 (₹18,000 rent + ₹2,500 maintenance).",  # wrong total, same working
    "Total monthly outlay: ₹18,000 + ₹2,500 = ₹25,500.",                    # wrong arithmetic
    "Total monthly outlay is ₹2,05,000.",                                  # ten times too large
    "Total monthly outlay is ₹20,500, covering rent of ₹18,000 and maintenance of ₹2,500.",  # no operator written
])
def test_an_unsourced_money_figure_blocks_whatever_the_ratio(total):
    v = verify(f"{RENT} {total}", evidence=LEASE, emit_counters=False)
    assert v.status == "BLOCK" and _money_note(v) and v.unsourced_money
    assert v.as_dict()["unsourced_money"]


def test_operands_must_be_sourced_for_a_derivation_to_count():
    answer = f"{RENT} Total monthly outlay is ₹21,000 (₹18,000 rent + ₹3,000 parking)."
    v = verify(answer, evidence=LEASE, emit_counters=False)
    assert v.status == "BLOCK" and _money_note(v)


def test_a_founder_figure_never_blocks():
    given = figures("My total budget is ₹5 lakh.")
    v = verify(f"{RENT} Keep ₹5 lakh as your total budget for the fit-out.", evidence=LEASE, given_figures=given,
               emit_counters=False)
    assert not _money_note(v) and v.unsourced_money == []


def test_money_is_compared_as_normalised_figures():
    src = [_ev("Founder plan. Total budget is ₹5,00,000 for the first 90 days.", "plan.pdf · page 1")]
    v = verify("The plan's total budget for the first 90 days is ₹5 lakh.", evidence=src, emit_counters=False)
    assert v.unsourced_money == [] and not _money_note(v)
    src = [_ev("Founder plan. Total budget is ₹5 lakh for the first 90 days.", "plan.pdf · page 1")]
    v = verify("The plan's total budget for the first 90 days is ₹5,00,000.", evidence=src, emit_counters=False)
    assert v.unsourced_money == [] and not _money_note(v)


def test_a_founder_figure_inside_an_unsupported_sentence_is_not_a_money_claim():
    """The sentence stays unsupported (its wording does not match), but its only money is the founder's ₹5 lakh and a
    sourced ₹18,000, so the money rule must not block it."""
    given = figures("My total budget is ₹5 lakh.")
    sentence = "Your ₹5 lakh budget easily covers the ₹18,000 deposit."
    v = verify(f"{RENT} {sentence}", evidence=LEASE, given_figures=given, emit_counters=False)
    assert sentence in v.unsupported
    assert v.unsourced_money == [] and not _money_note(v)


def test_scope_b_no_sources_means_no_money_block_but_an_explicit_disclosure():
    v = verify("Total monthly outlay is ₹20,500.", evidence=[], emit_counters=False)
    assert v.status == "PASS_WITH_DISCLOSURES" and not _money_note(v)
    assert NOTE_NO_SOURCES in " ".join(v.notes)


def test_no_disclosure_when_the_only_money_is_the_founders():
    given = figures("My total budget is ₹5 lakh.")
    v = verify("Keep ₹5 lakh as your total budget.", evidence=[], given_figures=given, emit_counters=False)
    assert NOTE_NO_SOURCES not in " ".join(v.notes)


def test_calculated_money_must_show_its_working_even_with_an_off_topic_source():
    off_topic = [_ev("Hyderabad food delivery market grew 12% in 2024.", "market report")]
    bare = verify("Month 1 outlay is ₹20,500 [CALCULATED].", evidence=off_topic, emit_counters=False)
    assert bare.status == "BLOCK" and _money_note(bare)          # short line: kept by the topic-word floor
    long_line = "Month 1 total outlay for rent, maintenance and staff salaries is ₹20,500 [CALCULATED]."
    longer = verify(long_line, evidence=off_topic, emit_counters=False)
    assert longer.status == "BLOCK" and _money_note(longer)      # kept because the source is off topic
    shown = verify("Month 1 outlay is ₹20,500 (₹18,000 rent + ₹2,500 maintenance) [CALCULATED].",
                   evidence=LEASE + off_topic, emit_counters=False)
    assert not _money_note(shown)


def test_known_hole_assumption_tagged_money_escapes_the_rule():
    """KNOWN HOLE (DEF-CC-032 spec §10; register): the model writes its own tags. When this changes, change this test
    with the spec that closes the hole."""
    off_topic = [_ev("Hyderabad food delivery market grew 12% in 2024.", "market report")]
    v = verify("Month 1 outlay is ₹20,500 [ASSUMPTION].", evidence=off_topic, emit_counters=False)
    assert not _money_note(v) and v.status != "BLOCK"


def test_direction_the_money_rule_only_tightens(monkeypatch):
    """Governance rule 12: with the rule off, verify() is the committed code; on 300 seeded answers the rule never
    makes a status less severe, never removes a note, and every status it raises carries the money note."""
    rank = {"PASS": 0, "PASS_WITH_DISCLOSURES": 1, "BLOCK": 2}
    rng = random.Random(32)
    nouns = "rent maintenance deposit outlay budget kiosk staff supplier".split()
    raised = 0
    for _ in range(300):
        amounts = [rng.choice([2500, 18000, 20500, 54000, 90000]) + rng.choice([0, 0, 7]) for _ in range(4)]
        sources = [_ev(f"The {rng.choice(nouns)} is ₹{a:,} per month.", f"doc {i}") for i, a in enumerate(amounts[:2])]
        parts = []
        for _ in range(rng.randint(1, 4)):
            a, b = rng.sample(amounts, 2)
            parts.append(rng.choice([
                f"The {rng.choice(nouns)} is ₹{a:,} per month.",
                f"The total {rng.choice(nouns)} is ₹{a + b:,} (₹{a:,} + ₹{b:,}).",
                f"Plan for ₹{a:,} in {rng.choice(nouns)} [CALCULATED].",
                f"Keep ₹{b:,} aside for {rng.choice(nouns)}.",
            ]))
        answer = " ".join(parts)
        evidence = sources if rng.random() < 0.8 else []
        given = figures(f"budget ₹{amounts[3]:,}") if rng.random() < 0.3 else frozenset()
        monkeypatch.setattr(O, "MONEY_RULE_ENABLED", False)
        before = verify(answer, evidence=evidence, given_figures=given, emit_counters=False)
        monkeypatch.setattr(O, "MONEY_RULE_ENABLED", True)
        after = verify(answer, evidence=evidence, given_figures=given, emit_counters=False)
        assert rank[after.status] >= rank[before.status], (answer, before.status, after.status)
        assert set(before.notes) <= set(after.notes)
        if after.status != before.status:
            raised += 1
            assert after.status == "BLOCK" and _money_note(after)
    assert raised, "the generator never exercised the rule"

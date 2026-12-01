"""DEF-CC-023 widened (GATE_FIXES_SPEC.md Part 1; SIGN-09, SIGN-10): founder and plan figures are restated inputs in
every sentence, not only in the four formerly exempt kinds.

W1: a sentence whose figures are all founder or plan figures is not checked.
W2: in a sentence mixing them with new figures, the founder and plan figures are taken out before the check; the new
    figures must still appear in a source.
Matching is by typed, normalised value (figures.Figure). Fake data only; no LLM.
"""
import logging

from apps.guardrails.figures import Figure, figures
from apps.guardrails.output import verify
from apps.knowledge.retrieval import Evidence

GIVEN = figures("My budget is ₹5 lakh.")
LEASE = "Lease. Monthly rent is ₹18,000 per month for the ground-floor unit."


def _ev(text):
    return Evidence(chunk_id="c", document_id="d", title="lease.pdf", source="lease.pdf", source_ref="lease.pdf",
                    source_date=None, score=1.0, text=text)


def test_w1_a_sentence_of_founder_figures_only_is_not_checked(caplog):
    with caplog.at_level(logging.INFO, logger="salaar.guardrails"):
        v = verify("Your budget is ₹5 lakh.", evidence=[_ev(LEASE)], given_figures=GIVEN)
    assert v.checked == 0 and v.unsupported == []
    rec = [r for r in caplog.records if getattr(r, "event", "") == "output_verification"][-1]
    assert rec.allowance_given_hits == 1


def test_w2_a_mixed_sentence_is_checked_without_the_founder_figure():
    sentence = "Your budget is ₹5 lakh, so the ₹18,000 rent fits."
    v = verify(sentence, evidence=[_ev(LEASE)], given_figures=GIVEN, emit_counters=False)
    assert v.checked == 1 and v.unsupported == []


def test_w2_a_wrong_new_figure_in_a_mixed_sentence_stays_unsupported():
    sentence = "Your budget is ₹5 lakh, so the ₹25,000 rent fits."
    v = verify(sentence, evidence=[_ev(LEASE)], given_figures=GIVEN, emit_counters=False)
    assert v.unsupported == [sentence]


def test_kind_matters_a_percentage_equal_in_number_is_still_checked():
    sentence = "The operating margin on the ground-floor unit is 5%."
    given = frozenset({Figure("number", 5.0)}) | GIVEN
    v = verify(sentence, evidence=[_ev(LEASE)], given_figures=given, emit_counters=False)
    assert v.checked == 1 and v.unsupported == [sentence]


def test_plan_figures_count_as_restated_inputs_too(caplog):
    plan = figures("| Primary Equipment | ₹1,90,000 |")
    with caplog.at_level(logging.INFO, logger="salaar.guardrails"):
        v = verify("The plan sets aside ₹1,90,000 for equipment.", evidence=[_ev(LEASE)], plan_figures=plan)
    assert v.checked == 0
    rec = [r for r in caplog.records if getattr(r, "event", "") == "output_verification"][-1]
    assert rec.allowance_plan_hits == 1


def test_def_cc_029_stays_pinned_without_a_founder_figure(monkeypatch):
    """No founder figure: ₹5 lakh against ₹5,00,000 was unsupported (DEF-CC-029). It is now fixed separately
    (NORMALISED_FIGURE_MATCH, SIGN-49): unsupported with that rule off, as pinned here before; supported with it on."""
    from apps.guardrails import output
    sentence = "Your budget is ₹5 lakh."
    source = [_ev("Founder plan. Total budget is ₹5,00,000 for 90 days.")]
    monkeypatch.setattr(output, "NORMALISED_FIGURE_MATCH", False)
    assert verify(sentence, evidence=source, emit_counters=False).unsupported == [sentence]
    monkeypatch.setattr(output, "NORMALISED_FIGURE_MATCH", True)
    assert verify(sentence, evidence=source, emit_counters=False).unsupported == []


def test_remove_figures_takes_out_only_the_allowed_typed_figures():
    from apps.guardrails.figures import remove_figures
    text = "Budget ₹5 lakh, rent Rs 18,000, margin 5% and ₹5,00,000 again."
    out = remove_figures(text, GIVEN)
    assert figures(out) == figures("rent Rs 18,000, margin 5%")
    assert "18,000" in out and "5%" in out and "lakh" not in out and "5,00,000" not in out


def test_direction_the_allowance_only_lifts_never_tightens():
    """Governance rule 12 (SIGN-11): over seeded random answers of ordinary checked sentences, adding founder figures
    never moves the status toward BLOCK and never un-supports a sentence a source supported."""
    import random
    rng = random.Random(23)
    rank = {"PASS": 0, "PASS_WITH_DISCLOSURES": 1, "BLOCK": 2}
    nouns = "rent deposit revenue margin kiosk lease bay unit staff supplier invoice payroll".split()
    for _ in range(300):
        amounts = [rng.choice([5, 12, 18, 25, 40, 75, 90]) * 1000 for _ in range(6)]
        founder = rng.sample(amounts, 2)
        source = [f"The {rng.choice(nouns)} {rng.choice(nouns)} is ₹{a:,} per month." for a in rng.sample(amounts, 3)]
        parts = []
        for _ in range(rng.randint(1, 6)):
            roll = rng.random()
            if roll < 0.35:
                parts.append(rng.choice(source))                                   # supported, maybe a founder figure
            elif roll < 0.6:
                parts.append(f"Your {rng.choice(nouns)} figure is ₹{rng.choice(founder):,}.")   # restated
            elif roll < 0.8:
                parts.append(f"Your {rng.choice(nouns)} figure is ₹{rng.choice(founder):,}, so the "
                             f"{rng.choice(nouns)} of ₹{rng.choice(amounts):,} fits.")          # mixed
            else:
                parts.append(f"The {rng.choice(nouns)} {rng.choice(nouns)} is ₹{rng.choice(amounts) + 7:,}.")  # wrong
        answer = " ".join(parts)
        evidence = [_ev(" ".join(source))] if rng.random() < 0.85 else []
        given = frozenset(Figure("money", float(a)) for a in founder)
        before = verify(answer, evidence=evidence, emit_counters=False)
        after = verify(answer, evidence=evidence, given_figures=given, emit_counters=False)
        assert rank[after.status] <= rank[before.status], (answer, before.status, after.status)
        supported_after = {s.sentence for s in after.sentences if s.supported}
        for s in before.sentences:
            if s.supported:
                assert s.sentence in supported_after, s.sentence     # a supported sentence is never touched

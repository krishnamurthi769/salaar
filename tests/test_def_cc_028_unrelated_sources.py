"""DEF-CC-028 (GATE_FIXES_SPEC.md Part 3; SIGN-10): sources that are not about an answer's claims do not block it.

The faithfulness BLOCK used to fire whenever any source was retrieved and faithfulness was below 0.4, labelled
"contradicted by evidence", even when every source was unrelated (Knowledge Base retrieval returns its top chunks for
almost any question). Now it also needs the RELEVANT sentences to fail: a sentence is relevant when it shares any
topic word with a source (rule B, SIGN-12; Rule 2's 0.60 overlap released a real contradiction, scenario 06).
Direction: lift only (governance rule 12): a block can be removed, never added, and a removed block is
PASS_WITH_DISCLOSURES with a note, never PASS. Counter (SIGN-10 amendment): `unrelated_sources_disclosed`.
"""
import logging
import random

from apps.guardrails import output as O
from apps.guardrails.output import verify
from apps.knowledge.retrieval import Evidence

NOTE = "The sources retrieved were not about"
MONEY_NOTE = "appears in no source and is not worked out from sourced figures"
# DEF-CC-032 (SIGN-13, scope b) runs after this rule and blocks a ₹ figure in no source even when the sources are
# unrelated. These tests isolate DEF-CC-028 by switching the money rule off; the composition is asserted separately.


def _ev(text, title="lease.pdf · page 2"):
    return Evidence(chunk_id="c", document_id="d", title=title, source="", source_ref="", source_date=None, score=1.0,
                    text=text)


LEASE = [_ev("Clause 2. Monthly rent for the ground-floor unit is Rs 18,000, payable by the 5th.")]
# No word in common with the bakery answer below. Under rule B even a shared "rs" makes a source relevant.
KB_OFF = [_ev("Cloud kitchen unit economics. Swiggy commission is 25 percent of order value.", "KB doc")]


def test_a_claim_the_relevant_source_contradicts_still_blocks():
    v = verify("The monthly rent for the ground-floor unit is Rs 25,000.", evidence=LEASE, emit_counters=False)
    assert v.status == "BLOCK"


def test_a_supported_relevant_claim_passes():
    v = verify("The monthly rent for the ground-floor unit is Rs 18,000.", evidence=LEASE, emit_counters=False)
    assert v.status == "PASS"


def test_unrelated_sources_do_not_block_and_the_answer_says_so(caplog, monkeypatch):
    answer = "Your bakery should open with 2 ovens costing ₹3 lakh in Pune."
    monkeypatch.setattr(O, "MONEY_RULE_ENABLED", False)
    with caplog.at_level(logging.INFO, logger="salaar.guardrails"):
        v = verify(answer, evidence=KB_OFF)
    assert v.status == "PASS_WITH_DISCLOSURES" and v.unsupported == [answer]
    assert any(n.startswith(NOTE) and "1 of the checked claims" in n for n in v.notes)
    rec = [r for r in caplog.records if getattr(r, "event", "") == "output_verification"][-1]
    assert rec.unrelated_sources_disclosed == 1


def test_composition_money_in_no_source_still_blocks_an_answer_this_rule_lifts():
    """DEF-CC-032 scope (b): sources were retrieved, so ₹3 lakh in no source blocks; both notes say why."""
    v = verify("Your bakery should open with 2 ovens costing ₹3 lakh in Pune.", evidence=KB_OFF, emit_counters=False)
    assert v.status == "BLOCK"
    assert any(n.startswith(NOTE) for n in v.notes) and any(MONEY_NOTE in n for n in v.notes)


def test_the_counter_stays_zero_when_nothing_is_lifted(caplog):
    with caplog.at_level(logging.INFO, logger="salaar.guardrails"):
        verify("The monthly rent for the ground-floor unit is Rs 25,000.", evidence=LEASE)
        verify("The monthly rent for the ground-floor unit is Rs 18,000.", evidence=LEASE)
    recs = [r for r in caplog.records if getattr(r, "event", "") == "output_verification"]
    assert [r.unrelated_sources_disclosed for r in recs] == [0, 0]


def test_direction_a_block_is_only_ever_removed_and_a_removed_block_is_disclosed(monkeypatch):
    """Governance rule 12. The committed rule's BLOCK condition is rebuilt from the verdict's own fields
    (sources used, checked, faithfulness; no leak, in scope), so no old code is needed to compare against."""
    monkeypatch.setattr(O, "MONEY_RULE_ENABLED", False)      # this rule's direction, in isolation
    rng = random.Random(28)
    topics = {
        "lease": "lease rent deposit ground floor unit landlord clause monthly",
        "kitchen": "kitchen swiggy commission order value delivery cloud menu",
        "bakery": "bakery ovens pune flour bread pastry counter morning",
    }
    seen_lift = seen_block = 0
    for _ in range(300):
        source_topics = rng.sample(list(topics), rng.randint(1, 2))
        evidence = [_ev(" ".join(rng.sample(topics[t].split(), 6)) + f" is ₹{rng.randint(1, 90) * 1000:,}.", t)
                    for t in source_topics]
        sentences = []
        for _ in range(rng.randint(1, 5)):
            t = rng.choice(list(topics))
            words = rng.sample(topics[t].split(), 5)
            sentences.append(f"The {' '.join(words)} is ₹{rng.randint(1, 90) * 1000:,}.")
        v = verify(" ".join(sentences), evidence=evidence, emit_counters=False)
        old_block = v.used_sources and v.checked > 0 and v.faithfulness < 0.4
        if v.status == "BLOCK":
            seen_block += 1
            assert old_block, "a block the committed rule would not have made"
        elif old_block:
            seen_lift += 1
            assert v.status == "PASS_WITH_DISCLOSURES", v.status
            assert any(n.startswith(NOTE) for n in v.notes), v.notes
    assert seen_lift and seen_block, (seen_lift, seen_block)     # the generator exercises both outcomes


def test_rule_b_a_contradiction_sharing_one_word_still_blocks():
    """Scenario 06's shape: only "burn" is shared, and the figures disagree. Under Rule 2's 0.60 this was lifted."""
    src = [_ev("The authorized capital is strictly ₹5,00,000 with monthly burn ₹35,000.", "Verified Financials")]
    v = verify("The startup has ₹99 Crore ARR and burn of ₹50 Crore.", evidence=src, emit_counters=False)
    assert v.status == "BLOCK"


def test_direction_holds_when_a_supported_sentence_has_no_topic_words(monkeypatch):
    """Rule 12's edge under rule B: a supported sentence made only of figures has no topic words, so it is not
    'relevant'. The committed rule does not block this answer (1 of 2 supported); the new rule must not either."""
    answer = "₹18,000. The monthly rent for the ground-floor unit is Rs 25,000."
    monkeypatch.setattr(O, "MONEY_RULE_ENABLED", False)      # this rule's direction, in isolation
    v = verify(answer, evidence=LEASE, emit_counters=False)
    assert v.checked == 2 and v.faithfulness == 0.5
    assert v.status != "BLOCK"

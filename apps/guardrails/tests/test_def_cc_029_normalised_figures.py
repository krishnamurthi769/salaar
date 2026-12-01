"""DEF-CC-029 (SIGN-49, CC_OPEN_LIST_2026-12-01.md; rule 12 - lifts only): an amount written another way is the same amount.

Measured 2026-12-01: "The budget is ₹5 lakh [1]" was held back against a source saying "Rs 5,00,000": the number test
compared raw digits (5 is not 500000). Now a sentence that fails is tried once more against each source with the money
and percent figures that SAME source states (by normalised value) taken out; the rest must pass the same two conditions
against that source. Only ever turns an unsupported sentence into a supported one. A sentence with a figure the
documents give for another item (DEF-CC-025) is never lifted, so this change never adds a block. No model, no network.
"""
import random
from types import SimpleNamespace

import pytest

from apps.guardrails import output
from apps.guardrails.output import verify


def _check(answer, *sources, rule=True, monkeypatch=None):
    if monkeypatch is not None:
        monkeypatch.setattr(output, "NORMALISED_FIGURE_MATCH", rule)
    return verify(answer, evidence=[SimpleNamespace(title=f"p{i}", text=s) for i, s in enumerate(sources, 1)],
                  emit_counters=False)


@pytest.mark.parametrize("answer,source", [
    ("The budget is ₹5 lakh [1].", "The approved budget is Rs 5,00,000 for setup."),
    ("The deposit is Rs 2.88 lakh, refundable at the end [1].", "Security deposit: Rs 2,88,000, refundable at the end."),
    ("The loan is ₹1.2 crore over five years [1].", "A loan of Rs 1,20,00,000 repayable over five years."),
])
def test_the_same_amount_written_another_way_is_supported(answer, source, monkeypatch):
    assert _check(answer, source, rule=False, monkeypatch=monkeypatch).unsupported     # before: held as unsupported
    after = _check(answer, source, rule=True, monkeypatch=monkeypatch)
    assert after.unsupported == [] and after.status != "BLOCK"


@pytest.mark.parametrize("answer,source", [
    ("The budget is ₹5 lakh [1].", "The approved budget is Rs 4,00,000 for setup."),        # a different amount
    ("The budget is ₹5 lakh [1].", "Rs 5,00,000 was spent on the neighbour's fit-out."),     # same amount, other words
])
def test_a_different_amount_or_an_unrelated_sentence_stays_unsupported(answer, source, monkeypatch):
    assert _check(answer, source, rule=True, monkeypatch=monkeypatch).unsupported


def test_a_figure_the_documents_give_for_another_item_is_never_lifted(monkeypatch):
    lease = "3. Monthly rent. Rs 48,000 per month.\n4. Security deposit. Six months' rent, Rs 2,88,000, refundable."
    answer = "Your monthly rent is Rs 2.88 lakh [1]."                                       # the deposit, in lakh
    # This test is about lifting; catching the contradiction is DEF-CC-025b's job (its own tests), so it is off here.
    monkeypatch.setattr(output, "CONTRADICTION_READS_NORMALISED", False)
    before = _check(answer, lease, rule=False, monkeypatch=monkeypatch)
    after = _check(answer, lease, rule=True, monkeypatch=monkeypatch)
    assert after.unsupported == before.unsupported == [answer] and after.contradicted == []


# ------------------------------------------------------------------ rule 12: lifts only (property test)
SUBJECTS = [("budget", 500000), ("security deposit", 288000), ("monthly rent", 48000), ("loan", 12000000)]


def _ways(value):
    lakh = value / 100000
    out = [f"Rs {value:,}".replace(",", ","), f"₹{value}"]
    if value >= 100000:
        out.append(f"₹{lakh:g} lakh")
    if value >= 10000000:
        out.append(f"₹{value / 10000000:g} crore")
    return out


def test_the_rule_only_lifts(monkeypatch):
    # This proves DEF-CC-029's own direction; DEF-CC-025b (a separate, tighten-only change on top) is off here.
    monkeypatch.setattr(output, "CONTRADICTION_READS_NORMALISED", False)
    rng = random.Random(29)
    lifted = 0
    for _ in range(400):
        facts = rng.sample(SUBJECTS, rng.randint(2, 4))
        source = " ".join(f"The {s} is {rng.choice(_ways(v))}." for s, v in facts)
        parts = ["Read the lease before you sign it."]
        for _ in range(rng.randint(1, 3)):
            s, v = rng.choice(SUBJECTS)
            if rng.random() < 0.3:
                v = rng.choice([v2 for _s, v2 in SUBJECTS])
            parts.append(f"The {s} is {rng.choice(_ways(v))} [1].")
        answer = " ".join(parts)
        before = _check(answer, source, rule=False, monkeypatch=monkeypatch)
        after = _check(answer, source, rule=True, monkeypatch=monkeypatch)
        assert set(after.unsupported) <= set(before.unsupported), (answer, source)
        assert after.contradicted == before.contradicted, (answer, source)
        assert set(after.unsourced_money) <= set(before.unsourced_money)
        if after.status == "BLOCK":
            assert before.status == "BLOCK", (answer, source)
        assert after.faithfulness >= before.faithfulness
        for key in ("pii_leaks", "scope_ok", "instructions_echoed", "checked", "citation_precision"):
            assert getattr(before, key) == getattr(after, key), key
        lifted += len(before.unsupported) - len(after.unsupported)
    assert lifted > 0

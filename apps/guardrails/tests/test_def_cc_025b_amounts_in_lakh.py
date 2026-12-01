"""DEF-CC-025b (SIGN-49; rule 12 - tighten only): a figure the documents give for another item is caught when it is
written in lakh or crore too.

Found 2026-12-01 while building DEF-CC-029: "Your monthly rent is Rs 2.88 lakh" against a lease whose rent is Rs 48,000
and whose deposit is Rs 2,88,000 was RELEASED with only a disclosure. DEF-CC-025 reads supported sentences, and this one
was unsupported only because 2.88 lakh is not the digits 2,88,000. Now a sentence that the normalised comparison
(DEF-CC-029) would support, but whose figure the documents give for another item, counts as contradicted, and the answer
is held back. It only ever adds a contradiction and raises a status to BLOCK. No model, no network.
"""
import random
from types import SimpleNamespace

import pytest

from apps.guardrails import output
from apps.guardrails.output import verify

LEASE = "3. Monthly rent. Rs 48,000 per month.\n4. Security deposit. Six months' rent, Rs 2,88,000, refundable."
GOOD = ("Keep the lease copy safe. The lease is for the premises. Pay the rent each month. The deposit is refundable. "
        "Read the lease before you sign.")


def _check(answer, source=LEASE, rule=True, monkeypatch=None):
    if monkeypatch is not None:
        monkeypatch.setattr(output, "CONTRADICTION_READS_NORMALISED", rule)
    return verify(answer, evidence=[SimpleNamespace(title="lease", text=source)], emit_counters=False)


def test_the_deposit_in_lakh_quoted_as_the_rent_is_held_back(monkeypatch):
    answer = GOOD + " Your monthly rent is Rs 2.88 lakh [1]."
    before = _check(answer, rule=False, monkeypatch=monkeypatch)
    assert before.status != "BLOCK"                                       # before: released with a disclosure
    after = _check(answer, rule=True, monkeypatch=monkeypatch)
    assert after.status == "BLOCK" and len(after.contradicted) == 1
    assert after.as_dict()["contradicted_count"] == 1


@pytest.mark.parametrize("answer", [
    "The security deposit is Rs 2.88 lakh, refundable [1].",              # right, in lakh
    "Your monthly rent is Rs 48 thousand [1].",                           # not a figure form this rule reads
    GOOD,
])
def test_right_figures_are_not_touched(answer, monkeypatch):
    assert _check(answer, rule=True, monkeypatch=monkeypatch).contradicted == []


def test_the_rule_only_adds_contradictions(monkeypatch):
    rng = random.Random(252)
    raised = 0
    forms = ["Rs 48,000", "Rs 0.48 lakh", "Rs 2,88,000", "Rs 2.88 lakh", "₹2.88 lakh", "₹48,000"]
    subjects = ["monthly rent", "security deposit", "deposit", "rent"]
    for _ in range(300):
        answer = " ".join([rng.choice(GOOD.split(". ")) + "."] +
                          [f"The {rng.choice(subjects)} is {rng.choice(forms)} [1]." for _ in range(rng.randint(1, 3))])
        before = _check(answer, rule=False, monkeypatch=monkeypatch)
        after = _check(answer, rule=True, monkeypatch=monkeypatch)
        assert set(before.contradicted) <= set(after.contradicted), answer
        if before.status == "BLOCK":
            assert after.status == "BLOCK"
        if after.status != before.status:
            assert after.status == "BLOCK"
            raised += 1
        for key in ("faithfulness", "checked", "unsupported", "unsourced_money", "pii_leaks", "scope_ok",
                    "faithfulness_blocked", "citation_precision"):
            assert getattr(before, key) == getattr(after, key), (key, answer)
    assert raised > 0

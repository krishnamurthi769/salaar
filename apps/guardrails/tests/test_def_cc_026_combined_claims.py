"""DEF-CC-026 (SIGN-49, CC_OPEN_LIST_2026-12-01.md; rule 12 - lifts only): a true sentence that combines two passages
is supported.

Measured 2026-12-01: "The rent is Rs 48,000 and the lock-in is eight months [1][2]" was held back when the two facts sit
in two passages: no single source held both. Now such a sentence is supported when it divides into 2+ consecutive parts
(at commas, semicolons, "and", "but", "while", "whereas"; neighbouring pieces may re-join, so a list stays one part) and
every part is held by one source: all its numbers there, 2+ of its words there and half its words. It is never lifted
when one of its amounts is one the documents give - or could be giving - for another item. Only ever turns unsupported
into supported.

Known limit (errs towards not lifting): a true amount is not lifted when another amount's source sentence ties with it
(the sample lease's deposit line also says "months' rent"). No model, no network.
"""
import random
from types import SimpleNamespace

import pytest

from apps.guardrails import output
from apps.guardrails.output import verify

RENT = "Monthly rent is Rs 48,000, payable by the 5th of each month."
LOCK = "Both parties are locked in for eight months from the start date."
LOCK8 = "Both parties are locked in for 8 months from the start date."
LICENCES = "The tenant must obtain the FSSAI licence and the GHMC trade licence before opening."
LEASE = "3. Monthly rent. Rs 48,000 per month.\n4. Security deposit. Six months' rent, Rs 2,88,000, refundable."


def _check(answer, sources, rule=True, monkeypatch=None):
    if monkeypatch is not None:
        monkeypatch.setattr(output, "CLAUSE_SUPPORT", rule)
    return verify(answer, evidence=[SimpleNamespace(title=f"p{i}", text=s) for i, s in enumerate(sources, 1)],
                  emit_counters=False)


@pytest.mark.parametrize("answer,sources", [
    ("The rent is Rs 48,000 a month and the lock-in is eight months [1][2].", [RENT, LOCK]),
    ("You need the FSSAI and GHMC trade licences, and the lock-in runs eight months [2][3].", [RENT, LOCK, LICENCES]),
    ("Both parties are locked in for eight months; the monthly rent is Rs 48,000 [1][2].", [RENT, LOCK]),
])
def test_a_true_sentence_from_two_passages_is_supported(answer, sources, monkeypatch):
    assert _check(answer, sources, rule=False, monkeypatch=monkeypatch).unsupported == [answer]
    after = _check(answer, sources, rule=True, monkeypatch=monkeypatch)
    assert after.unsupported == [] and after.status != "BLOCK"


@pytest.mark.parametrize("answer,sources", [
    ("The rent is Rs 48,000 a month and the lock-in is twelve months [1][2].", [RENT, LOCK]),   # one part wrong
    ("The lock-in is eight months and the monthly rent is Rs 2,88,000 [1].", [LOCK, LEASE]),     # the deposit's amount
    # each strictness condition on its own (numbers from two passages, so the single-source rule cannot hold it):
    ("The rent is Rs 48,000 a month, the lock-in is 8 months and the deposit is refundable [1][2].",   # 1 word only
     [RENT, LOCK8, "All amounts paid are refundable on exit."]),
    ("The rent is Rs 48,000 a month and both parties are locked in for 12 months [1][2].",             # wrong number
     [RENT, LOCK8]),
    ("The rent is Rs 48,000 a month, and both parties are bound for 8 months under a lock-in clause with heavy "
     "cash penalties [1][2].", [RENT, LOCK8]),                                                          # under half
])
def test_a_sentence_with_a_wrong_or_invented_part_is_not_lifted(answer, sources, monkeypatch):
    before = _check(answer, sources, rule=False, monkeypatch=monkeypatch)
    assert before.unsupported == [answer]                    # precondition: the single-source rule does not hold it
    after = _check(answer, sources, rule=True, monkeypatch=monkeypatch)
    assert after.unsupported == before.unsupported


def test_known_limit_a_tie_is_not_lifted(monkeypatch):
    answer = "The lock-in is eight months and the monthly rent is Rs 48,000 [1]."
    assert _check(answer, [LOCK, LEASE], rule=True, monkeypatch=monkeypatch).unsupported == [answer]


# ------------------------------------------------------------------ rule 12: lifts only (property test)
FACTS = [("monthly rent", "Rs 48,000"), ("security deposit", "Rs 2,88,000"), ("lock-in", "eight months"),
         ("notice period", "three months"), ("maintenance", "Rs 6,000")]
WRONG = ["Rs 96,000", "twelve months", "Rs 12,000", "two months"]


def test_the_rule_only_lifts(monkeypatch):
    rng = random.Random(26)
    lifted = 0
    for _ in range(400):
        facts = rng.sample(FACTS, rng.randint(2, 4))
        sources = [f"The {name} is {value} under this lease." for name, value in facts]
        parts = []
        for _ in range(rng.randint(2, 3)):
            name, value = rng.choice(FACTS)
            if rng.random() < 0.3:
                value = rng.choice(WRONG)
            parts.append(f"the {name} is {value}")
        answer = rng.choice([", ", " and ", "; "]).join(parts).capitalize() + " [1]."
        before = _check(answer, sources, rule=False, monkeypatch=monkeypatch)
        after = _check(answer, sources, rule=True, monkeypatch=monkeypatch)
        assert set(after.unsupported) <= set(before.unsupported), (answer, sources)
        assert after.contradicted == before.contradicted, (answer, sources)
        assert set(after.unsourced_money) <= set(before.unsourced_money), (answer, sources)
        if after.status == "BLOCK":
            assert before.status == "BLOCK", (answer, sources)
        for key in ("pii_leaks", "scope_ok", "instructions_echoed", "checked"):
            assert getattr(before, key) == getattr(after, key), key
        lifted += len(before.unsupported) - len(after.unsupported)
    assert lifted > 0

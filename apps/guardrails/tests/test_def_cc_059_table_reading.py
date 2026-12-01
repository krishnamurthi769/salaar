"""DEF-CC-059 T1 (SIGN-47, CC_TABLE_CHECK_SPEC.md; rule 12 - lifts only): the budget checker reads a ```table block
with a label before the JSON the way the page draws it.

Found 2026-12-01: 13 of 59 saved ```table blocks were called "malformed"; 6 of them were valid tables with a label on
the fence line ("```table Setup budget split {...}", or the prompt's own "rows of related values —"). The page draws
these (DEF-CC-044); the checker rejected them, and in a plan that held the whole answer back.

Now such a block is never "malformed". Its rows are read only in a plan answer (the one place "malformed" was an
ERROR); elsewhere it is skipped, so the lines checked are exactly those checked before. Really broken JSON stays
malformed. "Before" in the property test is the same code with the label pattern switched off and (since T2) every
broken block counting, which is the code as it was: T1's new lines run under `if labelled`, T2's under `_names_budget`.
No model, no network.
"""
import json
import random
import re

import pytest

from apps.guardrails.critic import CriticAgent
from apps.ops import financial_invariants as fi
from apps.pipeline.business_context import extract_business_context

PLAN = {"total_budget": 500000.0, "items": []}
TABLE = {"title": "Setup budget", "columns": ["Item", "Amount", "Share"],
         "rows": [["Kitchen equipment", "₹2,00,000", "40%"], ["Deposit", "₹1,50,000", "30%"],
                  ["Working capital", "₹1,50,000", "30%"]]}


def _block(label="", data=TABLE, broken=False):
    body = json.dumps(data, ensure_ascii=False)
    if broken:
        body, n = re.subn(r'\],\s*\["', '], "', body, count=1)   # a row missing its "[": really broken
        assert n == 1
    return f"```table{(' ' + label) if label else ''}\n{body}\n```" if not label else f"```table {label} {body}\n```"


def _malformed(text, plan=False):
    _, _, meta = fi.parse_budget_allocations(text, return_metadata=True, read_labelled=plan)
    return meta["malformed_json"]


@pytest.fixture
def before(monkeypatch):
    """The checker as it was: the label pattern never matches, and (since T2) every broken block counts."""
    def switch():
        monkeypatch.setattr(fi, "_FENCE_LABEL", re.compile(r"(?!)"))
        monkeypatch.setattr(fi, "_names_budget", lambda text: True)
    return switch


@pytest.mark.parametrize("label", ["Setup budget split", "rows of related values  —", "Budget (₹)"])
def test_a_titled_table_the_page_draws_is_not_malformed(label, before):
    text = "Here is the split.\n\n" + _block(label)
    assert not _malformed(text) and not _malformed(text, plan=True)
    before()
    assert _malformed(text) and _malformed(text, plan=True)        # before: rejected


def test_in_a_plan_its_rows_are_read_and_checked():
    items, total, _ = fi.parse_budget_allocations(_block("Setup budget split"), return_metadata=True, read_labelled=True)
    assert [name for name, *_ in items] == ["Kitchen equipment", "Deposit", "Working capital"]
    # ...so a plan whose titled table does not add up is still held back, now for the real reason.
    bad = {**TABLE, "rows": TABLE["rows"] + [["Marketing", "₹90,000", "18%"]]}
    report = fi.FinancialInvariantValidator.scan_text_and_tables(
        _block("Setup budget split", bad), total_budget=500000.0, authoritative_plan=PLAN)
    rules = {v.rule_id for v in report.violations}
    assert "MALFORMED_JSON_TABLE" not in rules and rules & {"BUDGET_OVERALLOCATION", "BUDGET_SUM_RECONCILIATION",
                                                             "PERCENTAGE_SUM_MISMATCH"}, rules


def test_outside_a_plan_its_rows_are_not_read_as_before():
    items, _, meta = fi.parse_budget_allocations(_block("Setup budget split"), return_metadata=True)
    assert items == [] and not meta["malformed_json"]


@pytest.mark.parametrize("text", [
    _block("Setup budget split", broken=True),                   # a label, then broken JSON
    _block(broken=True),                                         # broken JSON
    "```table Setup budget\nsplit " + json.dumps(TABLE) + "\n```",   # a label over two lines: the page can't draw it
])
def test_what_the_page_cannot_draw_stays_malformed(text):
    assert _malformed(text) and _malformed(text, plan=True)


def test_a_plain_table_is_unchanged():
    assert not _malformed(_block()) and not _malformed(_block(), plan=True)


# ------------------------------------------------------------------ rule 12: lifts only (property test)
PROSE = ["Start with one delivery zone.", "Keep a cash reserve.", "Hire two cooks first.", "List on both apps."]
LABELS = ["", "", "Setup budget split", "rows of related values  —", "Budget (₹)", "Where the money goes"]
PIPE = ("| Category | Budget (₹) | % of Total |\n|---|---:|---:|\n| Equipment | ₹2,00,000 | 40% |\n"
        "| Deposit | ₹1,50,000 | 30% |\n| Reserve | ₹1,50,000 | 30% |")


def _random_answer(rng):
    parts = [rng.choice(PROSE)]
    for _ in range(rng.randint(1, 3)):
        kind = rng.random()
        if kind < 0.6:
            rows = [list(r) for r in TABLE["rows"]]
            if rng.random() < 0.4:
                rows.append(["Marketing", f"₹{rng.choice([40, 90, 150])},000", f"{rng.choice([8, 18, 30])}%"])
            title = rng.choice(["Setup budget", "Budget allocation", "Competitors", "Monthly costs"])
            parts.append(_block(rng.choice(LABELS), {**TABLE, "title": title, "rows": rows}, broken=rng.random() < 0.25))
        elif kind < 0.8:
            parts.append("## Startup budget\n" + PIPE)
        else:
            parts.append(rng.choice(PROSE))
    return "\n\n".join(parts)


def test_the_change_only_lifts(before, monkeypatch):
    rng = random.Random(59)
    ctx = extract_business_context("Food delivery startup in Hyderabad with a 5 lakh budget, give me a 90 day plan")
    label, names_budget = fi._FENCE_LABEL, fi._names_budget
    lifted = 0
    for _ in range(300):
        text = _random_answer(rng)
        for plan in (PLAN, None):
            kw = dict(context=ctx, deliverables=["cost_model"], task_type="budget", total_budget=500000.0,
                      authoritative_plan=plan, goal="5 lakh budget plan")
            monkeypatch.setattr(fi, "_FENCE_LABEL", label)
            monkeypatch.setattr(fi, "_names_budget", names_budget)
            after = CriticAgent.evaluate(text, **kw)
            before()
            was = CriticAgent.evaluate(text, **kw)
            # Never stricter: an answer that passed before passes now.
            assert after.passed or not was.passed, text
            others = lambda ev: sorted((f.dimension, f.severity, f.issue) for f in ev.findings if f.dimension != "financial")
            assert others(after) == others(was), text
            fin = lambda ev: sorted((f.severity, f.issue) for f in ev.findings if f.dimension == "financial")
            if plan is None:
                # Outside a plan: exactly the same findings, less the "malformed" warning for drawable tables.
                assert [x for x in fin(was) if x[1] != "MALFORMED_JSON_TABLE"] == \
                       [x for x in fin(after) if x[1] != "MALFORMED_JSON_TABLE"], text
                assert len(fin(after)) <= len(fin(was)), text
            if after.passed and not was.passed:
                lifted += 1
    assert lifted > 0

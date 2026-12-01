"""DEF-CC-059 T2 (SIGN-47, CC_TABLE_CHECK_SPEC.md; narrowed under SIGN-49; rule 12 - lifts only): a broken ```table
block is a "malformed budget table" only if it names a budget or carries a rupee figure.

Found 2026-12-01: the "malformed" check ran before the reader looked at what a table was about, so a broken competitor
table held a whole plan back as a budget problem. Now a broken block counts only if it names a budget (the header words
the reader already uses for pipe tables) or carries a rupee figure - narrowed because the answer check does not read
figures inside a broken table, so a broken money table ("Gross margin calculation", "Key lease figures") must still
hold a plan back. "Before" in the property test is the same code with every broken block counting, which is the code
as it was. No model, no network.
"""
import json
import random
import re

import pytest

from apps.guardrails.critic import CriticAgent
from apps.ops import financial_invariants as fi
from apps.pipeline.business_context import extract_business_context

PLAN = {"total_budget": 500000.0, "items": []}


def _broken(title, columns=("Name", "Strength"), rows=(("Brand A", "Fast delivery"), ("Brand B", "Low prices"))):
    body = json.dumps({"title": title, "columns": list(columns), "rows": [list(r) for r in rows]}, ensure_ascii=False)
    body, n = re.subn(r'\],\s*\["', '], "', body, count=1)       # a row missing its "["
    assert n == 1
    return f"```table\n{body}\n```"


def _malformed(text, plan=False):
    return fi.parse_budget_allocations(text, return_metadata=True, read_labelled=plan)[2]["malformed_json"]


@pytest.fixture
def before(monkeypatch):
    def switch():
        monkeypatch.setattr(fi, "_names_budget", lambda text: True)
    return switch


@pytest.mark.parametrize("title", ["Competitors in Hyderabad", "Your first 90 days", "Delivery apps compared"])
def test_a_broken_table_about_something_else_is_not_a_budget_problem(title, before):
    text = "Here is the field.\n\n" + _broken(title)
    assert not _malformed(text) and not _malformed(text, plan=True)
    before()
    assert _malformed(text, plan=True)                           # before: it held the plan back


@pytest.mark.parametrize("text", [
    _broken("Setup budget"),
    _broken("Where the money goes", columns=("Item", "Allocation")),
    _broken("First spend", rows=(("Capital outlay", "₹2,00,000"), ("Deposit", "₹1,50,000"))),
    _broken("STARTUP CAPITAL"),
])
def test_a_broken_budget_table_still_holds_a_plan_back(text):
    assert _malformed(text) and _malformed(text, plan=True)
    report = fi.FinancialInvariantValidator.scan_text_and_tables(text, total_budget=500000.0, authoritative_plan=PLAN)
    assert "MALFORMED_JSON_TABLE" in {v.rule_id for v in report.violations}


def test_the_prompts_sample_format_copied_alone_is_not_a_budget_problem():
    """Moved here from test_def_cc_059_table_reading.py (it was "stays malformed" under T1 alone): the model copied
    the prompt's format line and wrote no table. It names no budget, so there is nothing to check."""
    text = '```table rows of related values — {"title","columns":[...],"rows":[[...]]}\n```'
    assert not _malformed(text) and not _malformed(text, plan=True)


@pytest.mark.parametrize("title,rows", [
    ("Gross margin calculation", (("Dish price", "₹250"), ("Food cost", "₹90"))),
    ("Key lease figures", (("Monthly rent", "Rs 48,000"), ("Deposit", "Rs 2,88,000"))),
    ("Funding round", (("Seed round", "1.5 crore"), ("Angel cheque", "25 lakh"))),
])
def test_a_broken_table_with_rupee_figures_still_holds_a_plan_back(title, rows):
    """SIGN-49 narrowing: the answer check does not read figures inside a broken table, so these must still count."""
    assert _malformed(_broken(title, columns=("Item", "Amount"), rows=rows), plan=True)


@pytest.mark.parametrize("title,rows", [
    ("GST Scheme Comparison", (("Composition", "5% of turnover"), ("Regular", "18% with input credit"))),
    ("Your first 90 days", (("Month 1", "Register with FSSAI"), ("Month 2", "Launch on two apps"))),
])
def test_a_broken_table_without_money_is_let_through(title, rows):
    assert not _malformed(_broken(title, columns=("Item", "Detail"), rows=rows), plan=True)


def test_a_valid_table_is_unchanged():
    body = json.dumps({"title": "Competitors", "columns": ["Name", "Strength"], "rows": [["A", "Fast"], ["B", "Cheap"]]})
    assert not _malformed(f"```table\n{body}\n```")


# ------------------------------------------------------------------ rule 12: lifts only (property test)
TITLES = ["Competitors", "Setup budget", "Budget allocation", "90-day timeline", "Initial capital", "Delivery apps"]
PROSE = ["Start with one delivery zone.", "Keep a cash reserve.", "Hire two cooks first."]
GOOD = {"title": "Setup budget", "columns": ["Item", "Amount", "Share"],
        "rows": [["Kitchen equipment", "₹2,00,000", "40%"], ["Deposit", "₹1,50,000", "30%"], ["Reserve", "₹1,50,000", "30%"]]}


def _random_answer(rng):
    parts = [rng.choice(PROSE)]
    for _ in range(rng.randint(1, 3)):
        if rng.random() < 0.5:
            parts.append(_broken(rng.choice(TITLES)))
        else:
            data = {**GOOD, "title": rng.choice(TITLES)}
            if rng.random() < 0.4:
                data["rows"] = GOOD["rows"] + [["Marketing", "₹90,000", "18%"]]
            parts.append("```table\n" + json.dumps(data, ensure_ascii=False) + "\n```")
    return "\n\n".join(parts)


def test_the_change_only_lifts(before, monkeypatch):
    rng = random.Random(5902)
    ctx = extract_business_context("Food delivery startup in Hyderabad with a 5 lakh budget, give me a 90 day plan")
    names_budget = fi._names_budget
    lifted = 0
    for _ in range(300):
        text = _random_answer(rng)
        for plan in (PLAN, None):
            kw = dict(context=ctx, deliverables=["cost_model"], task_type="budget", total_budget=500000.0,
                      authoritative_plan=plan, goal="5 lakh budget plan")
            monkeypatch.setattr(fi, "_names_budget", names_budget)
            after = CriticAgent.evaluate(text, **kw)
            before()
            was = CriticAgent.evaluate(text, **kw)
            assert after.passed or not was.passed, text
            # Only the "malformed" finding may go; every other finding is identical.
            rest = lambda ev: sorted((f.dimension, f.severity, f.issue) for f in ev.findings
                                     if f.issue != "MALFORMED_JSON_TABLE")
            assert rest(after) == rest(was), text
            if after.passed and not was.passed:
                lifted += 1
    assert lifted > 0

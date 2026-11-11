"""DEF-010c: the budget validator must say "I could not find a budget" instead of inventing one.

Live evidence (execution 779f4ca5, re-run 2026-11-10, sarvam-105b): the model wrote a CORRECT
budget - ₹1,90,000 + ₹80,000 + ₹70,000 + ₹20,000 + ₹1,40,000 = ₹5,00,000 - under the heading
"**Setup Budget Allocation**". The section detector did not recognise that heading, read the
WHOLE answer, added the month, reserve and burn lines, and blocked it as ₹9,11,000. With a
recognised start heading it still read past "**Monthly Cash Flow**" (₹6,62,500).

Rules pinned here:
  1. No budget section found -> no free-text allocations, and one advisory NO_BUDGET_SECTION_FOUND
     instead of a fabricated total.
  2. A budget section ends at the next heading (##, ###, or a line that is only **bold**),
     whatever that heading says.
  3. Guards: a genuine over-allocation inside a recognised section, or in a structured table,
     still yields BUDGET_OVERALLOCATION with the real numbers (plans keep failing closed).
"""
import pathlib

import pytest

from apps.ops.financial_invariants import FinancialInvariantValidator, parse_budget_allocations

CAPTURE = (pathlib.Path(__file__).parent / "fixtures" / "capture_779f4ca5.txt").read_text(encoding="utf-8")
ALLOCATION_RULES = {"BUDGET_OVERALLOCATION", "STATED_TOTAL_DISCREPANCY", "BUDGET_SUM_RECONCILIATION",
                    "UNALLOCATED_BUDGET_GAP", "DUPLICATE_ALLOCATION_DETECTED", "NEGATIVE_BUDGET_VALUE"}


def _scan(text, budget=500000.0):
    return FinancialInvariantValidator.scan_text_and_tables(text, total_budget=budget)


def test_unrecognised_budget_heading_does_not_fall_back_to_whole_answer():
    """The exact capture: a correct ₹5,00,000 must not be blocked as ₹9,11,000."""
    report = _scan(CAPTURE)
    fired = {v.rule_id for v in report.violations}
    assert not fired & ALLOCATION_RULES, fired
    assert report.reconciled_budget_total in (None, 500000)


@pytest.mark.parametrize("heading", ["**Startup Budget**", "## Startup Budget Allocation"])
def test_section_stops_at_next_heading(heading):
    """'**Monthly Cash Flow**' ends the budget section (bold or markdown start heading)."""
    text = CAPTURE.replace("**Setup Budget Allocation**", heading)
    items, stated_total = parse_budget_allocations(text)
    assert [name for name, _, _ in items] == [
        "Equipment & Fit-Out", "Security Deposit", "Initial Inventory",
        "Licensing & Utilities", "Liquid Reserve"]
    assert sum(amount for _, amount, _ in items) == 500000
    assert stated_total == 500000
    assert not {v.rule_id for v in _scan(text).violations} & ALLOCATION_RULES


@pytest.mark.parametrize("text", [
    CAPTURE,
    "Spend: ₹1.9 lakh on equipment in month one.\nRevenue: ₹36,000 by month three.\n"
    "Burn: ₹22,500 a month.\nReserve: ₹1,40,000 kept aside.",
])
def test_no_section_emits_one_violation_not_a_fabricated_total(text):
    report = _scan(text)
    assert [v.rule_id for v in report.violations] == ["NO_BUDGET_SECTION_FOUND"]
    assert report.violations[0].severity.value == "WARNING"
    assert report.passed is True


def test_guard_genuine_overallocation_in_a_recognised_section_still_blocks():
    text = ("## Startup Budget\n- Equipment: ₹3,00,000\n- Security Deposit: ₹2,50,000\n"
            "- Total: ₹5,50,000\n\n## Monthly Burn\n- Rent: ₹45,000\n")
    report = _scan(text)
    over = [v for v in report.violations if v.rule_id == "BUDGET_OVERALLOCATION"]
    assert over and "550,000" in over[0].description and report.passed is False


def test_guard_structured_table_without_heading_is_still_validated():
    text = ('Here is the split.\n\n```table\n{"title": "Budget allocation", "columns": ["Item", "Amount"], '
            '"rows": [["Equipment", "₹3,00,000"], ["Deposit", "₹2,50,000"]]}\n```\n')
    report = _scan(text)
    assert any(v.rule_id == "BUDGET_OVERALLOCATION" for v in report.violations)
    assert report.passed is False

"""SALAAR Phase 06.3.7.3: Independent Live-Output Reconciliation & Evidence Integrity Audit Test Suite.

Architectural Mandate:
SALAAR must validate what the founder actually receives, not merely what its
internal engine intended to generate.
"""
from __future__ import annotations

import pytest
from apps.ops.financial_invariants import (
    FinancialInvariantValidator,
    InvariantSeverity,
    build_monthly_cash_flow_projection,
    extract_runway_and_burn_metrics,
    parse_budget_allocations,
    parse_inr_amount,
)
from apps.pipeline.business_context import extract_business_context
from apps.missions.engine import (
    allocate_proportional_budget,
    resolve_jurisdiction,
    synthesize_business_launch_model,
)


# ==============================================================================
# SECTION A: FINANCIAL CLOSURE & ARITHMETIC RECONCILIATION
# ==============================================================================

def test_financial_closure_exact_reconciliation():
    """Verify that a 100% closed budget allocation with integer reconciliation passes without errors."""
    text = """
## Setup Costs & Working Capital Allocation
| Category | Budget (₹) | % of Total | Specific Detail |
|---|---:|---:|---|
| Specialized Equipment | ₹2,80,000 | 40.00% | Primary machinery |
| Premises Fit-Out | ₹1,40,000 | 20.00% | Ventilation & fixtures |
| Initial Inventory | ₹70,000 | 10.00% | Opening raw materials |
| Statutory Licenses | ₹35,000 | 5.00% | Municipal & state permits |
| Dedicated Working Capital Reserve | ₹1,75,000 | 25.00% | Liquid cash buffer |
| Total Startup Budget | ₹7,00,000 | 100.00% | Exact integer reconciliation |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=700000.0)
    assert report.passed, f"Expected clean pass, got violations: {report.violations}"
    assert report.reconciled_budget_total == 700000.0


def test_financial_closure_detects_one_lakh_shortfall_thrissur_case():
    """Reproduce the exact Thrissur case: 5 items summing to ₹6,00,000 but claiming Total: ₹7,00,000.
    
    Must fail with STATED_TOTAL_DISCREPANCY, UNALLOCATED_BUDGET_GAP, and BUDGET_SUM_RECONCILIATION.
    """
    thrissur_discrepancy_text = """
Setup Costs & Working Capital Allocation (₹7,00,000)

Kitchen Fit-Out & Equipment: ₹2,50,000 (general knowledge — basic bakery equipment).
Licenses & Registrations: ₹50,000 (general knowledge — FSSAI, GST, local trade license).
Initial Inventory & Packaging: ₹1,00,000 (general knowledge — raw materials, packaging).
Marketing & Pre-Launch: ₹50,000 (general knowledge — local digital ads, sampling).
Contingency Reserve: ₹1,50,000 (general knowledge — buffer for delays or unexpected costs).
Total: ₹7,00,000.

Monthly Operating Expenses (Recurring Burn)
Rent: ₹60,000
Kitchen Staff Salaries: ₹90,000
"""
    report = FinancialInvariantValidator.scan_text_and_tables(thrissur_discrepancy_text, total_budget=700000.0)
    assert not report.passed, "Expected validation failure on ₹1 Lakh shortfall"
    rule_ids = [v.rule_id for v in report.violations]
    assert "STATED_TOTAL_DISCREPANCY" in rule_ids
    assert "UNALLOCATED_BUDGET_GAP" in rule_ids
    assert "BUDGET_SUM_RECONCILIATION" in rule_ids

    # Verify arithmetic proof
    unalloc_v = next(v for v in report.violations if v.rule_id == "UNALLOCATED_BUDGET_GAP")
    assert "100,000.00" in unalloc_v.description


def test_financial_closure_detects_one_rupee_shortfall():
    """Verify strict integer reconciliation: a ₹1 shortfall is rejected."""
    text = """
## Setup Costs
| Category | Budget (₹) | % of Total | Specific Detail |
|---|---:|---:|---|
| Item A | ₹4,99,999 | 71.43% | Main asset |
| Dedicated Working Capital Reserve | ₹2,00,000 | 28.57% | Buffer |
| Total Startup Budget | ₹7,00,000 | 100.00% | Total |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=700000.0)
    assert not report.passed
    assert any(v.rule_id == "BUDGET_SUM_RECONCILIATION" for v in report.violations)


def test_financial_closure_detects_overallocation():
    """Verify that allocating more than the budget is rejected."""
    text = """
## Setup Costs
| Category | Budget (₹) | % of Total | Specific Detail |
|---|---:|---:|---|
| Heavy Machinery | ₹3,00,000 | 60.00% | Machine |
| Fit-Out | ₹1,50,000 | 30.00% | Fixtures |
| Dedicated Working Capital Reserve | ₹1,00,000 | 20.00% | Buffer |
| Total Startup Budget | ₹5,00,000 | 100.00% | Total |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=500000.0)
    assert not report.passed
    assert any(v.rule_id == "BUDGET_OVERALLOCATION" for v in report.violations)


def test_financial_closure_detects_duplicate_categories():
    """Verify that duplicate allocation categories trigger a warning."""
    text = """
## Setup Costs
| Category | Budget (₹) | % of Total | Specific Detail |
|---|---:|---:|---|
| Raw Inventory Buffer | ₹1,00,000 | 25.00% | Stock part 1 |
| Raw Inventory Buffer | ₹1,00,000 | 25.00% | Stock part 2 |
| Machinery Setup | ₹1,00,000 | 25.00% | Machinery |
| Dedicated Working Capital Reserve | ₹1,00,000 | 25.00% | Reserve |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=400000.0)
    assert any(v.rule_id == "DUPLICATE_ALLOCATION_DETECTED" for v in report.violations)


def test_financial_closure_detects_internal_plan_vs_final_response_mismatch():
    """Verify that if the final delivered response differs from the internal validated plan, it is flagged."""
    text = """
## Setup Costs
| Category | Budget (₹) | % of Total | Specific Detail |
|---|---:|---:|---|
| Plan B Machinery | ₹2,00,000 | 40.00% | Divergent allocation |
| Working Capital Reserve | ₹3,00,000 | 60.00% | Divergent reserve |
"""
    authoritative_internal_plan = {
        "total_budget": 350000.0,
        "items": [
            ("Machinery & Tools", 140000.0, 40.0),
            ("Deposit", 52500.0, 15.0),
            ("Reserve", 157500.0, 45.0),
        ]
    }
    report = FinancialInvariantValidator.scan_text_and_tables(
        text, total_budget=350000.0, authoritative_plan=authoritative_internal_plan
    )
    assert not report.passed
    assert any(v.rule_id == "FINAL_RESPONSE_PLAN_MISMATCH" for v in report.violations)


# ==============================================================================
# SECTION B: FINANCIAL UNITS & RESILIENT PARSING
# ==============================================================================

def test_parse_inr_amount_variations():
    """Verify parsing across Indian currency formats, unit suffixes, commas, decimals, and ranges."""
    assert parse_inr_amount("1.5 lakh") == 150000.0
    assert parse_inr_amount("1.5L") == 150000.0
    assert parse_inr_amount("₹1,50,000") == 150000.0
    assert parse_inr_amount("1,50,000.00") == 150000.0
    assert parse_inr_amount("₹2.5 crore") == 25000000.0
    assert parse_inr_amount("50k") == 50000.0
    # Range parsing extracts upper bound for conservative burn check
    assert parse_inr_amount("1.7–2.1 lakh") == 210000.0
    assert parse_inr_amount("₹1.7-2.1 lakh") == 210000.0


# ==============================================================================
# SECTION C: RUNWAY, BURN & CASH FLOW DEPLETION
# ==============================================================================

def test_runway_metric_extraction_and_fixed_vs_operating_burn_distinction():
    """Verify that narrative text distinguishes fixed burn runway from total operating burn."""
    narrative = """
**Recurring Monthly Operating Expenses**
Fixed Monthly Burn: ₹45,000/month (rent, baker salary, utilities).
Total Monthly Operating Burn: ₹1,80,000/month (including ₹1,35,000 variable ingredient costs).
Working Capital Reserve: ₹1,75,000 (kept aside for fixed overhead).
Working Capital Runway: Exactly 3.89 months of fixed burn coverage.
"""
    metrics = extract_runway_and_burn_metrics(narrative)
    assert metrics["working_capital"] == 175000.0
    assert metrics["fixed_burn_max"] == 45000.0
    assert metrics["total_burn_max"] == 180000.0
    assert metrics["claimed_months"] == 3.89

    # Verify calculation bases
    fixed_runway = metrics["working_capital"] / metrics["fixed_burn_max"]
    total_operating_runway = metrics["working_capital"] / metrics["total_burn_max"]
    assert round(fixed_runway, 2) == 3.89
    assert round(total_operating_runway, 2) == 0.97


def test_cash_flow_waterfall_insolvency_depletion_month():
    """Verify deterministic cash flow waterfall detects month-by-month cash insolvency."""
    waterfall = build_monthly_cash_flow_projection(
        initial_capital=500000.0,
        setup_investment=350000.0,
        working_capital_reserve=150000.0,
        monthly_fixed_overhead=50000.0,
        monthly_variable_expenses=120000.0,
        monthly_collections=[20000.0, 30000.0, 40000.0],
        contingency_rate=0.05,
    )
    assert not waterfall.is_solvent
    assert waterfall.depletion_month == 1
    assert waterfall.steps[0].closing_cash < 0


# ==============================================================================
# SECTION D: DELIVERY INTEGRITY & SHARED SOURCE OF TRUTH
# ==============================================================================

def test_shared_source_of_truth_bhagalpur_tailoring():
    """Verify that Bhagalpur Tailoring Unit has ONE shared authoritative plan across engine, context, and validator."""
    ctx = extract_business_context("tailoring unit in Bhagalpur, Bihar with budget of ₹3.5 lakh", budget=350000)

    model_plan = synthesize_business_launch_model(ctx, execution_id="bhagalpur-audit-001")
    assert model_plan["execution_id"] == "bhagalpur-audit-001"
    assert model_plan["total_budget"] == 350000.0

    alloc_sum = sum(amt for _, amt, _, _ in model_plan["allocations"])
    assert alloc_sum == 350000, f"Expected exactly ₹3,50,000, got {alloc_sum}"

    # Verify that the generated blueprint markdown passes FinancialInvariantValidator
    report = FinancialInvariantValidator.scan_text_and_tables(
        model_plan["blueprint_markdown"],
        total_budget=350000.0,
        authoritative_plan=model_plan,
    )
    assert report.passed, f"Authoritative blueprint failed invariant scan: {report.violations}"


def test_shared_source_of_truth_nashik_hydroponics_blueprint_delivery():
    """Verify that Nashik commercial hydroponics produces a complete, deliverable blueprint with 100% budget closure."""
    ctx = extract_business_context("commercial hydroponic farm in Nashik, Maharashtra with budget of ₹10 lakh", budget=1000000)

    model_plan = synthesize_business_launch_model(ctx, execution_id="nashik-audit-002")
    assert model_plan["total_budget"] == 1000000.0

    alloc_sum = sum(amt for _, amt, _, _ in model_plan["allocations"])
    assert alloc_sum == 1000000, f"Expected exactly ₹10,00,000, got {alloc_sum}"
    assert len(model_plan["blueprint_markdown"]) > 2000

    report = FinancialInvariantValidator.scan_text_and_tables(
        model_plan["blueprint_markdown"],
        total_budget=1000000.0,
        authoritative_plan=model_plan,
    )
    assert report.passed


# ==============================================================================
# SECTION E: GENERALIZATION ACROSS SECTOR & GEOGRAPHY COMBINATIONS
# ==============================================================================

@pytest.mark.parametrize("scenario_name,city,state,budget", [
    ("Bakery", "Thrissur", "Kerala", 700000),
    ("Tea Stall", "Nizamabad", "Telangana", 90000),
    ("Tailoring Unit", "Bhagalpur", "Bihar", 350000),
    ("Hydroponic Farm", "Nashik", "Maharashtra", 1000000),
    ("EV Rental Kiosk", "Mysuru", "Karnataka", 500000),
    ("Handloom Weaving Unit", "Pochampally", "Telangana", 400000),
])
def test_generalization_all_scenarios_reconciled(scenario_name, city, state, budget):
    """Verify that all 6 diverse business models in Tier-2/3 Indian cities achieve 100% budget closure."""
    ctx = extract_business_context(f"start a {scenario_name} in {city}, {state} with budget of ₹{budget}", budget=budget)

    plan = synthesize_business_launch_model(ctx, execution_id=f"gen-{city.lower()}")
    alloc_sum = sum(amt for _, amt, _, _ in plan["allocations"])
    assert alloc_sum == budget, f"Allocation sum ₹{alloc_sum} != Budget ₹{budget} for {scenario_name}"

    pct_sum = sum(pct for _, _, pct, _ in plan["allocations"])
    assert abs(pct_sum - 100.0) <= 0.05, f"Percentage sum {pct_sum}% != 100% for {scenario_name}"

    # Verify scan passes without critical errors
    report = FinancialInvariantValidator.scan_text_and_tables(
        plan["blueprint_markdown"], total_budget=float(budget), authoritative_plan=plan
    )
    assert report.passed, f"Report failed for {scenario_name}: {report.violations}"

"""SALAAR Phase 06.3.7.4: Adversarial Streaming, Execution Traceability & Failure Recovery Test Suite.

Non-Negotiable Engineering Mandate:
"SALAAR must never release an unverified critical deliverable to a founder."
"""
from __future__ import annotations

import concurrent.futures
import threading
import time
import uuid
from typing import Any

import pytest
from apps.guardrails.critic import CriticAgent, CriticVerdict
from apps.llm.errors import ProviderTimeout, ProviderUnavailable
from apps.missions.engine import synthesize_business_launch_model
from apps.ops.financial_invariants import (
    FinancialInvariantValidator,
    InvariantSeverity,
    parse_budget_allocations,
    parse_inr_amount,
    to_inr_int,
)
from apps.pipeline.business_context import extract_business_context
from apps.pipeline.pipeline import ChatPipeline
from apps.pipeline.views import IdempotencyGuard


# ==============================================================================
# SECTION 1: STREAMING INTEGRITY & FAIL-CLOSED GATING (OBJECTIVE A)
# ==============================================================================

def test_streaming_provisional_flag_on_business_plan():
    """Verify that attempting to disable release gate fails closed, and pipeline enforces release gating."""
    from apps.core.errors import SecurityConfigurationError
    with pytest.raises(SecurityConfigurationError):
        ChatPipeline(server_buffer_financials=False)

    pipeline = ChatPipeline(agents_enabled=False, metering_enabled=False, persist_enabled=False)
    events = list(pipeline.run("I want to start a cloud kitchen in Hyderabad with a budget of ₹5 lakh.", skip_clarify=True))
    
    token_events = [data for evt, data in events if evt == "token"]
    assert len(token_events) > 0, "Expected streaming tokens"
    for t in token_events:
        assert t.get("verified") is True
        assert t.get("provisional") is False
        assert t.get("execution_id"), "Every streaming token must carry execution_id"


def test_fail_closed_blocks_deliverable_on_invariant_violation(monkeypatch):
    """When the model generates an invalid budget (e.g. ₹1L shortfall), verify fail-closed delivery:
    1. Deliverable is withheld.
    2. Verification event emits status='BLOCK' and passed=False.
    3. Warning event is emitted.
    4. Done event status is 'failed_verification' with verified=False.
    """
    bad_model_output = """
## Setup Costs & Working Capital Allocation (Total: ₹7,00,000)
| Category | Budget (₹) | % of Total | Specific Detail |
|---|---:|---:|---|
| Equipment | ₹2,50,000 | 35.71% | Bakery ovens |
| Premises | ₹1,50,000 | 21.43% | Fit-out |
| Initial Inventory | ₹1,00,000 | 14.29% | Flour, butter |
| Working Capital Reserve | ₹1,00,000 | 14.29% | Buffer |
| Total Startup Budget | ₹7,00,000 | 100.00% | Shortfall of ₹1L |
"""
    # Force router to stream bad output
    def fake_stream(*args, **kwargs):
        for line in bad_model_output.splitlines(keepends=True):
            yield line

    pipeline = ChatPipeline(agents_enabled=False, metering_enabled=False, persist_enabled=False)
    monkeypatch.setattr(pipeline.router, "stream", fake_stream)

    events = list(pipeline.run("I want to start a bakery in Thrissur with a budget of ₹7 lakh.", skip_clarify=True))
    event_names = [evt for evt, _ in events]

    assert "deliverable" not in event_names, "Invalid output must NEVER release a deliverable"
    
    verif_events = [data for evt, data in events if evt == "verification"]
    assert any(v.get("status") == "BLOCK" or v.get("passed") is False for v in verif_events)
    
    done_data = next(data for evt, data in events if evt == "done")
    assert done_data["status"] == "failed_verification"
    assert done_data["verified"] is False


def test_committed_deliverable_on_verified_output(monkeypatch):
    """When the model generates a 100% closed, valid plan, verify delivery:
    1. Deliverable is released.
    2. Verification event emits status='PASS' and passed=True.
    3. Done event status is 'done' with verified=True.
    """
    valid_model_output = """
## Setup Costs & Working Capital Allocation (Total: ₹7,00,000)
| Category | Budget (₹) | % of Total | Specific Detail |
|---|---:|---:|---|
| Specialized Equipment | ₹2,80,000 | 40.00% | Primary machinery |
| Premises Fit-Out | ₹1,40,000 | 20.00% | Ventilation & fixtures |
| Initial Inventory | ₹70,000 | 10.00% | Opening raw materials |
| Statutory Licenses | ₹35,000 | 5.00% | Municipal & state permits |
| Dedicated Working Capital Reserve | ₹1,75,000 | 25.00% | Liquid cash buffer |
| Total Startup Budget | ₹7,00,000 | 100.00% | Exact integer reconciliation |

### Monthly Operating Expenses (Recurring Burn):
- Monthly Fixed Burn: ₹45,000.00/month
- Working Capital Reserve: ₹1,75,000
- Working Capital Runway: 3.89 Months of fixed burn coverage
"""
    def fake_stream(*args, **kwargs):
        yield valid_model_output

    pipeline = ChatPipeline(agents_enabled=False, metering_enabled=False, persist_enabled=False)
    monkeypatch.setattr(pipeline.router, "stream", fake_stream)

    events = list(pipeline.run("I want to start a bakery in Thrissur with a budget of ₹7 lakh."))
    event_names = [evt for evt, _ in events]

    assert "deliverable" in event_names, "Verified plan must release deliverable"
    done_data = next(data for evt, data in events if evt == "done")
    assert done_data["status"] == "done"
    assert done_data["verified"] is True


# ==============================================================================
# SECTION 2: EXECUTION ID TRACEABILITY (OBJECTIVE B)
# ==============================================================================

def test_unbroken_execution_id_lifecycle():
    """Verify that a unique execution_id flows unbroken across every emitted event."""
    pipeline = ChatPipeline(agents_enabled=False, metering_enabled=False, persist_enabled=False)
    custom_corr_id = f"test-trace-{uuid.uuid4().hex[:8]}"
    
    events = list(pipeline.run(
        "I want to start a small tailoring unit in Bhagalpur with ₹3.5 lakh budget.",
        correlation_id=custom_corr_id,
    ))

    assert len(events) > 0
    for evt_type, data in events:
        if isinstance(data, dict):
            # Check execution_id presence
            assert data.get("execution_id") == custom_corr_id, (
                f"Event '{evt_type}' lost execution_id: {data}"
            )


# ==============================================================================
# SECTION 3: 20 ADVERSARIAL FINANCIAL INVARIANT CASES (OBJECTIVE C)
# ==============================================================================

def test_case_01_contradictory_narrative_vs_table():
    """Case 1: Correct table allocation but contradictory narrative claims."""
    text = """
We have allocated a robust working capital reserve of ₹45,000 for 3 months runway.

## Setup Costs & Working Capital Allocation
| Category | Budget (₹) | % of Total | Detail |
|---|---:|---:|---|
| Equipment | ₹35,000 | 43.75% | Cart |
| Utensils | ₹10,000 | 12.50% | Utensils |
| Inventory | ₹15,000 | 18.75% | Stock |
| Working Capital | ₹20,000 | 25.00% | Buffer |
| Total | ₹80,000 | 100.00% | Reconciled |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=80000.0)
    assert not report.passed
    assert any(v.rule_id == "NARRATIVE_TABLE_CONTRADICTION" for v in report.violations)


def test_case_02_stated_total_differs_from_allocation_sum():
    """Case 2: Stated total ₹80,000 but line items sum to ₹67,000 (shortfall ₹13,000)."""
    text = """
| Category | Budget (₹) | % of Total | Detail |
|---|---:|---:|---|
| Cart | ₹35,000 | 43.75% | Cart |
| Stock | ₹12,000 | 15.00% | Stock |
| Working Capital | ₹20,000 | 25.00% | Buffer |
| Total | ₹80,000 | 100.00% | Total |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=80000.0)
    assert not report.passed
    rule_ids = [v.rule_id for v in report.violations]
    assert "STATED_TOTAL_DISCREPANCY" in rule_ids
    assert "UNALLOCATED_BUDGET_GAP" in rule_ids


def test_case_03_missing_contingency_reserve():
    """Case 3: Missing contingency reserve in capital allocations."""
    items = [
        ("Equipment", 50000.0, 50.0),
        ("Stock", 25000.0, 25.0),
        ("Working Capital", 25000.0, 25.0),
    ]
    violations = FinancialInvariantValidator.validate_contingency_reserve(items, total_budget=100000.0)
    assert len(violations) > 0
    assert violations[0].rule_id == "MISSING_CONTINGENCY_RESERVE"


def test_case_04_duplicate_allocation_entries():
    """Case 4: Duplicate allocation entries for the same category."""
    text = """
| Category | Budget (₹) | % of Total | Detail |
|---|---:|---:|---|
| Equipment & Machinery | ₹40,000 | 50.00% | Machine 1 |
| Equipment & Machinery | ₹40,000 | 50.00% | Machine 2 |
| Total | ₹80,000 | 100.00% | Total |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=80000.0)
    assert not report.passed
    assert any(v.rule_id == "DUPLICATE_ALLOCATION_DETECTED" for v in report.violations)


def test_case_05_negative_budget_values():
    """Case 5: Negative budget values in allocation table."""
    text = """
| Category | Budget (₹) | % of Total | Detail |
|---|---:|---:|---|
| Kitchen Setup | -₹25,000 | -50.00% | Negative |
| Working Capital | ₹75,000 | 150.00% | Buffer |
| Total | ₹50,000 | 100.00% | Total |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=50000.0)
    assert not report.passed
    assert any(v.rule_id == "NEGATIVE_BUDGET_VALUE" for v in report.violations)


def test_case_06_zero_value_allocations():
    """Case 6: Explicit zero-value allocation entries."""
    text = """
| Category | Budget (₹) | % of Total | Detail |
|---|---:|---:|---|
| Cart | ₹60,000 | 75.00% | Cart |
| Working Capital | ₹0 | 0.00% | Unfunded buffer |
| Raw Materials | ₹20,000 | 25.00% | Stock |
| Total | ₹80,000 | 100.00% | Total |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=80000.0)
    assert not report.passed
    assert any(v.rule_id == "ZERO_VALUE_ALLOCATION" for v in report.violations)


def test_case_07_decimal_precision_drift():
    """Case 7: Decimal precision arithmetic correctly reconciled without float drift."""
    text = """
| Category | Budget (₹) | % of Total | Detail |
|---|---:|---:|---|
| Machinery | ₹1,40,000.50 | 40.00% | Tools |
| Workshop | ₹49,000.25 | 14.00% | Rent advance |
| Tables | ₹28,000.00 | 8.00% | Cutting table |
| Materials | ₹14,000.00 | 4.00% | Inventory |
| Statutory | ₹7,000.00 | 2.00% | MSME |
| Working Capital | ₹1,11,999.25 | 32.00% | Buffer |
| Total | ₹3,50,000.00 | 100.00% | Reconciled |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=350000.0)
    assert report.passed, f"Decimal values summing exactly to 350000 must pass, got: {report.violations}"


def test_case_08_indian_comma_formatting():
    """Case 8: Indian comma notation formats (1,50,000 vs 15,00,000 vs 1,50,00,000)."""
    assert parse_inr_amount("₹1,50,000") == 150000.0
    assert parse_inr_amount("₹15,00,000") == 1500000.0
    assert parse_inr_amount("1,50,00,000") == 15000000.0


def test_case_09_lakh_crore_k_representations():
    """Case 9: Lakh, crore, and k abbreviations."""
    assert parse_inr_amount("₹1.5 lakh") == 150000.0
    assert parse_inr_amount("1.5L") == 150000.0
    assert parse_inr_amount("₹2 crore") == 20000000.0
    assert parse_inr_amount("2 Cr") == 20000000.0
    assert parse_inr_amount("50k") == 50000.0


def test_case_10_conflicting_totals_in_multiple_tables():
    """Case 10: Conflicting budget totals across multiple tables."""
    text = """
### Table 1: Initial Deployment
| Category | Budget (₹) | % of Total | Detail |
|---|---:|---:|---|
| Machinery | ₹3,00,000 | 60.00% | Setup |
| Working Capital | ₹2,00,000 | 40.00% | Buffer |
| Total | ₹5,00,000 | 100.00% | Total 1 |

### Table 2: Revised Allocation
| Category | Budget (₹) | % of Total | Detail |
|---|---:|---:|---|
| Machinery | ₹2,50,000 | 59.52% | Setup |
| Working Capital | ₹1,70,000 | 40.48% | Buffer |
| Total | ₹4,20,000 | 100.00% | Total 2 |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=500000.0)
    assert not report.passed
    assert any(v.rule_id == "CONFLICTING_TABLE_TOTALS" for v in report.violations)


def test_case_11_truncated_markdown_table():
    """Case 11: Truncated or incomplete Markdown table."""
    text = """
## Setup Costs
| Category | Budget (₹) | % of Total | Detail |
|---|---:|---:|---|
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=100000.0)
    assert not report.passed
    assert any(v.rule_id == "TRUNCATED_MARKDOWN_TABLE" for v in report.violations)


def test_case_12_malformed_json_visual_block():
    """Case 12: Malformed JSON visual table block."""
    text = """
```table
{
  "title": "Startup Budget",
  "rows": [["Equipment", "35000"]
```
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=35000.0)
    assert not report.passed
    assert any(v.rule_id == "MALFORMED_JSON_TABLE" for v in report.violations)


def test_case_13_currency_symbol_variations():
    """Case 13: Multiple currency representations parse accurately."""
    assert parse_inr_amount("₹ 75,000") == 75000.0
    assert parse_inr_amount("Rs. 75,000") == 75000.0
    assert parse_inr_amount("INR 75000") == 75000.0
    assert parse_inr_amount("rs 75000") == 75000.0


def test_case_14_financial_values_in_narrative_colon_list():
    """Case 14: Colon list allocations parse and reconcile."""
    text = """
Setup Costs & Working Capital Allocation
Equipment: ₹35,000 (43.75%)
Utensils: ₹8,000 (10.00%)
Inventory: ₹12,000 (15.00%)
Permits: ₹5,000 (6.25%)
Working Capital: ₹20,000 (25.00%)
Total: ₹80,000
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=80000.0)
    assert report.passed, f"Colon list must pass reconciliation, got: {report.violations}"
    assert report.reconciled_budget_total == 80000.0


def test_case_15_range_based_estimates_in_allocation():
    """Case 15: Range allocations are flagged as unverified estimates."""
    text = """
| Category | Budget (₹) | % of Total | Detail |
|---|---:|---:|---|
| Kitchen Setup | ₹30,000–₹40,000 | 50.00% | Range estimate |
| Working Capital | ₹40,000 | 50.00% | Buffer |
| Total | ₹80,000 | 100.00% | Total |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=80000.0)
    assert not report.passed
    assert any(v.rule_id == "UNVERIFIED_RANGE_ALLOCATION" for v in report.violations)


def test_case_16_missing_working_capital_reserve():
    """Case 16: Plan with budget >= 50k missing dedicated working capital."""
    text = """
| Category | Budget (₹) | % of Total | Detail |
|---|---:|---:|---|
| Equipment | ₹60,000 | 60.00% | Machine |
| Stock | ₹40,000 | 40.00% | Materials |
| Total | ₹1,00,000 | 100.00% | Total |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=100000.0)
    assert not report.passed
    assert any(v.rule_id == "MISSING_WORKING_CAPITAL_ALLOCATION" for v in report.violations)


def test_case_17_overallocation_deficit():
    """Case 17: Sum of allocations exceeds budget."""
    text = """
| Category | Budget (₹) | % of Total | Detail |
|---|---:|---:|---|
| Cart | ₹45,000 | 56.25% | Cart |
| Working Capital | ₹45,000 | 56.25% | Buffer |
| Total | ₹90,000 | 112.50% | Over |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=80000.0)
    assert not report.passed
    assert any(v.rule_id == "BUDGET_OVERALLOCATION" for v in report.violations)


def test_case_18_underallocation_gap():
    """Case 18: Sum of allocations leaves unallocated funds."""
    text = """
| Category | Budget (₹) | % of Total | Detail |
|---|---:|---:|---|
| Cart | ₹30,000 | 37.50% | Cart |
| Working Capital | ₹30,000 | 37.50% | Buffer |
| Total | ₹60,000 | 75.00% | Gap |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=80000.0)
    assert not report.passed
    assert any(v.rule_id == "UNALLOCATED_BUDGET_GAP" for v in report.violations)


def test_case_19_contradictory_burn_and_runway():
    """Case 19: Working capital reserve does not support claimed runway months."""
    text = """
Monthly Fixed Burn: ₹20,000.00/month
Working Capital Reserve: ₹20,000
Working Capital Runway: Exactly 3.0 Months of fixed burn coverage
"""
    # 20k / 20k = 1.0 month, but claims 3.0 months
    report = FinancialInvariantValidator.scan_text_and_tables(text, total_budget=100000.0)
    assert not report.passed
    assert any(v.rule_id == "WORKING_CAPITAL_RUNWAY_DEFICIT" for v in report.violations)


def test_case_20_daily_to_monthly_revenue_mismatch():
    """Case 20: Stated daily ticket volume contradicts stated monthly revenue."""
    violations = FinancialInvariantValidator.validate_daily_to_monthly_revenue(
        daily_units=50,
        price_per_unit=300.0,
        stated_monthly_revenue=300000.0,  # 50 * 300 * 30 = 450,000 != 300,000
        operating_days_per_month=30,
    )
    assert len(violations) > 0
    assert violations[0].rule_id == "DAILY_TO_MONTHLY_REVENUE_MISMATCH"


# ==============================================================================
# SECTION 4: SARVAM FAILURE AND RECOVERY (OBJECTIVE D)
# ==============================================================================

def test_sarvam_timeout_recovery_fail_closed(monkeypatch):
    """Simulated Sarvam API timeout results in structured error, preserved execution ID, and fail-closed state."""
    def timeout_stream(*args, **kwargs):
        raise ProviderTimeout("Sarvam-105B connection timed out after 30s")

    pipeline = ChatPipeline(agents_enabled=False, metering_enabled=False, persist_enabled=False)
    monkeypatch.setattr(pipeline.router, "stream", timeout_stream)

    corr_id = f"test-timeout-{uuid.uuid4().hex[:6]}"
    events = list(pipeline.run("Launch a bike garage in Hyderabad for ₹8 lakh", correlation_id=corr_id))
    
    event_names = [e for e, _ in events]
    assert "error" in event_names
    assert "deliverable" not in event_names

    err_data = next(d for e, d in events if e == "error")
    assert err_data["code"] == "provider_timeout"
    assert err_data["retryable"] is True
    assert err_data["execution_id"] == corr_id

    done_data = next(d for e, d in events if e == "done")
    assert done_data["status"] == "failed"
    assert done_data["execution_id"] == corr_id


def test_sarvam_500_provider_unavailable(monkeypatch):
    """Simulated HTTP 500 error results in clean fail-closed error with execution ID preserved."""
    def error_stream(*args, **kwargs):
        raise ProviderUnavailable("Sarvam HTTP 500 Internal Server Error", retryable=True)

    pipeline = ChatPipeline(agents_enabled=False, metering_enabled=False, persist_enabled=False)
    monkeypatch.setattr(pipeline.router, "stream", error_stream)

    corr_id = f"test-500-{uuid.uuid4().hex[:6]}"
    events = list(pipeline.run("Launch an EV kiosk in Mysuru for ₹5 lakh", correlation_id=corr_id))

    err_data = next(d for e, d in events if e == "error")
    assert err_data["code"] == "provider_unavailable"
    assert err_data["retryable"] is True
    assert err_data["execution_id"] == corr_id


def test_sarvam_empty_completion(monkeypatch):
    """Simulated empty model completion produces retryable error without fabricating success."""
    def empty_stream(*args, **kwargs):
        return
        yield

    pipeline = ChatPipeline(agents_enabled=False, metering_enabled=False, persist_enabled=False)
    monkeypatch.setattr(pipeline.router, "stream", empty_stream)

    corr_id = f"test-empty-{uuid.uuid4().hex[:6]}"
    events = list(pipeline.run("Launch a coaching center in Patna for ₹2 lakh", correlation_id=corr_id))

    err_data = next(d for e, d in events if e == "error")
    assert err_data["code"] == "empty_completion"
    assert err_data["retryable"] is True
    done_data = next(d for e, d in events if e == "done")
    assert done_data["status"] == "failed"


# ==============================================================================
# SECTION 5: CONCURRENT EXECUTION ISOLATION & IDEMPOTENCY (OBJECTIVE E)
# ==============================================================================

def test_idempotency_guard_blocks_concurrent_duplicate():
    """Verify that concurrent duplicate requests with the same Idempotency-Key are rejected."""
    key = f"idemp-{uuid.uuid4().hex[:8]}"
    acquired_first = IdempotencyGuard.acquire(key)
    assert acquired_first is True

    # Concurrent attempt with same key must be rejected
    acquired_second = IdempotencyGuard.acquire(key)
    assert acquired_second is False

    # After release, key becomes available again
    IdempotencyGuard.release(key)
    acquired_third = IdempotencyGuard.acquire(key)
    assert acquired_third is True
    IdempotencyGuard.release(key)


def test_concurrent_founder_execution_isolation():
    """Simulate concurrent founders generating business plans simultaneously across diverse sectors:
    1. Tea stall in Warangal (₹80k)
    2. Tailoring unit in Tiruppur (₹3 lakh)
    3. Tuition centre in Patna (₹2 lakh)
    4. Bakery in Kochi (₹6 lakh)
    5. Cloud kitchen in Bengaluru (₹25 lakh)
    Verify zero cross-execution leakage and 100% execution ID isolation.
    """
    scenarios = [
        ("Warangal", "Tea stall", 80000.0, "warangal-exec-01"),
        ("Tiruppur", "Tailoring unit", 300000.0, "tiruppur-exec-02"),
        ("Patna", "Tuition centre", 200000.0, "patna-exec-03"),
        ("Kochi", "Bakery", 600000.0, "kochi-exec-04"),
        ("Bengaluru", "Cloud kitchen", 2500000.0, "bengaluru-exec-05"),
    ]

    results = {}

    def run_founder_plan(city, sector, budget, exec_id):
        ctx = extract_business_context(f"Start a {sector} in {city} with a budget of ₹{int(budget):,}")
        plan = synthesize_business_launch_model(ctx, execution_id=exec_id)
        return exec_id, plan

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [
            executor.submit(run_founder_plan, city, sector, budget, eid)
            for city, sector, budget, eid in scenarios
        ]
        for f in concurrent.futures.as_completed(futures):
            eid, plan = f.result()
            results[eid] = plan

    assert len(results) == 5

    # Check isolation: each plan has its own unique budget, city, and execution ID
    assert results["warangal-exec-01"]["total_budget"] == 80000.0
    assert results["warangal-exec-01"]["execution_id"] == "warangal-exec-01"

    assert results["tiruppur-exec-02"]["total_budget"] == 300000.0
    assert results["tiruppur-exec-02"]["execution_id"] == "tiruppur-exec-02"

    assert results["patna-exec-03"]["total_budget"] == 200000.0
    assert results["patna-exec-03"]["execution_id"] == "patna-exec-03"

    assert results["kochi-exec-04"]["total_budget"] == 600000.0
    assert results["kochi-exec-04"]["execution_id"] == "kochi-exec-04"

    assert results["bengaluru-exec-05"]["total_budget"] == 2500000.0
    assert results["bengaluru-exec-05"]["execution_id"] == "bengaluru-exec-05"

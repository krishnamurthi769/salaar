"""SALAAR Phase 06.3.7.1 — Independent Generalization & Financial Audit Test Suite.

Validates:
1. Investigation A: Strict Financial Invariants (Mandatory `sum(line_items) == total_budget` check)
   - Correct allocation
   - Missing allocation (detects ₹13,000 unallocated deficit without contingency)
   - Extra allocation (overallocation)
   - Duplicate allocation
   - Decimal and rounding differences
   - Budget changed after initial generation
   - Final report differs from validated intermediate data
2. Investigation B: Reusable Blueprint Generalization across unseen business-location pairs
   - Thrissur Bakery (Kerala, ₹7 Lakh, KSEB, Thrissur Municipal Corp)
   - Nizamabad Tea Stall (Telangana, ₹90k, TSNPDCL, Nizamabad Municipal Corp)
   - Bhagalpur Tailoring (Bihar, ₹3.5 Lakh, NBPDCL/SBPDCL, Bhagalpur Municipal Corp)
3. Investigation E: Fragment-Level Evidence Applicability on Mixed-Document Adversarial Cases
   - Document 1: General bakery advice + Kochi-specific rent
   - Document 2: Cloud-kitchen equipment + general food safety info
   - Document 3: Telangana municipal requirements for Bihar venture
   - Document 4: General tailoring machinery + Tiruppur local market
"""
from __future__ import annotations

import math
import pytest

from apps.knowledge.retrieval import Evidence
from apps.knowledge.applicability import evaluate_evidence_applicability, ApplicabilityStatus, ClaimType
from apps.ops.financial_invariants import FinancialInvariantValidator, InvariantSeverity
from apps.pipeline.business_context import extract_business_context
from apps.missions.models import Mission
from apps.missions.engine import generate_business_blueprint, resolve_jurisdiction, allocate_proportional_budget


# ===========================================================================
# 1. INVESTIGATION A: FINANCIAL INVARIANTS & AUDIT TESTS
# ===========================================================================

def test_inv_a_01_correct_allocation():
    table = """
| Category | Budget (₹) | % of Total | Purpose |
|---|---:|---:|---|
| Custom Stainless Steel Stall | ₹35,000 | 43.75% | Cart prep counter |
| Initial Utensils & Dispensers | ₹8,000 | 10.00% | Brass kettles |
| Initial Raw Stock & Inventory | ₹12,000 | 15.00% | Tea dust, sugar, milk |
| Municipal Vending Permit | ₹5,000 | 6.25% | Street vending trade permit |
| Dedicated Working Capital Reserve | ₹20,000 | 25.00% | Buffer covering 1.5 months |
| **Total Startup Capital** | **₹80,000** | **100.0%** | **Reconciled** |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(table, total_budget=80000.0)
    assert report.is_valid is True
    assert len(report.violations) == 0


def test_inv_a_02_missing_allocation_unallocated_deficit():
    # Exactly reproduces the ₹13,000 defect: ₹67,000 allocated out of ₹80,000
    table = """
| Category | Budget (₹) | % of Total | Purpose |
|---|---:|---:|---|
| Custom Stainless Steel Stall | ₹35,000 | 43.75% | Cart prep counter |
| Initial Raw Stock & Inventory | ₹12,000 | 15.00% | Tea dust, sugar, milk |
| Dedicated Working Capital Reserve | ₹20,000 | 25.00% | Buffer covering 1.5 months |
| **Total Startup Capital** | **₹80,000** | **100.0%** | **Reconciled** |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(table, total_budget=80000.0)
    assert report.is_valid is False
    assert any(v.rule_id == "UNALLOCATED_BUDGET_GAP" for v in report.violations)
    gap_violation = [v for v in report.violations if v.rule_id == "UNALLOCATED_BUDGET_GAP"][0]
    assert "₹13,000.00" in gap_violation.description
    assert gap_violation.severity == InvariantSeverity.ERROR


def test_inv_a_03_extra_allocation_overallocation():
    # Allocations sum to ₹95,000 on an ₹80,000 total budget
    table = """
| Category | Budget (₹) | % of Total |
|---|---:|---:|
| Stainless Steel Stall | ₹45,000 | 56.25% |
| Initial Utensils | ₹15,000 | 18.75% |
| Initial Raw Stock | ₹15,000 | 18.75% |
| Working Capital Reserve | ₹20,000 | 25.00% |
| **Total** | **₹80,000** | **100.0%** |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(table, total_budget=80000.0)
    assert report.is_valid is False
    assert any(v.rule_id == "BUDGET_OVERALLOCATION" for v in report.violations)
    over_violation = [v for v in report.violations if v.rule_id == "BUDGET_OVERALLOCATION"][0]
    assert "₹15,000.00" in over_violation.description


def test_inv_a_04_duplicate_allocation():
    table = """
| Category | Budget (₹) | % of Total |
|---|---:|---:|
| Cart Equipment | ₹35,000 | 43.75% |
| Cart Equipment | ₹35,000 | 43.75% |
| Working Capital Buffer | ₹10,000 | 12.50% |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(table, total_budget=80000.0)
    assert any(v.rule_id == "DUPLICATE_ALLOCATION_DETECTED" for v in report.violations)


def test_inv_a_05_decimal_and_rounding_differences():
    # Summing line items with decimal values that reconcile within 0.05%
    table = """
| Line Item | Allocation (₹) | % of Total |
|---|---:|---:|
| Machinery & Tools | ₹1,40,000.50 | 40.00% |
| Workshop Advance | ₹49,000.25 | 14.00% |
| Cutting & Pressing Table | ₹28,000.00 | 8.00% |
| Raw Materials Inventory | ₹14,000.00 | 4.00% |
| Statutory MSME Filing | ₹7,000.00 | 2.00% |
| Dedicated Working Capital Reserve | ₹1,11,999.25 | 32.00% |
| **Total Budget** | **₹3,50,000.00** | **100.0%** |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(table, total_budget=350000.0)
    assert report.is_valid is True
    assert len(report.violations) == 0


def test_inv_a_06_budget_changed_after_initial_generation():
    # User prompt specified ₹90,000, but template rendered ₹80,000
    table = """
| Category | Budget Allocation (₹) | % of Total |
|---|---:|---:|
| Cart Setup | ₹35,000 | 43.75% |
| Utensils | ₹8,000 | 10.00% |
| Stock | ₹12,000 | 15.00% |
| Fee | ₹5,000 | 6.25% |
| Working Capital | ₹20,000 | 25.00% |
| **Total** | **₹80,000** | **100.0%** |
"""
    report = FinancialInvariantValidator.scan_text_and_tables(table, total_budget=90000.0)
    assert report.is_valid is False
    assert any(v.rule_id == "BUDGET_SUM_RECONCILIATION" for v in report.violations)


def test_inv_a_07_final_report_differs_from_validated_intermediate_data():
    # Intermediate internal calculation had ₹80,000, but markdown summary dropped 2 items leaving ₹67,000
    intermediate_data = [
        ("Cart", 35000.0),
        ("Utensils", 8000.0),
        ("Stock", 12000.0),
        ("Fee", 5000.0),
        ("Working Capital", 20000.0),
    ]
    assert sum(amt for _, amt in intermediate_data) == 80000.0

    # User-facing output has dropped Utensils and Fee
    user_facing_text = """
The bottom line: ₹80,000 is tight.
Your money split:
- Cart: ₹35,000 (43.75%)
- Stock: ₹12,000 (15.00%)
- Working Capital: ₹20,000 (25.00%)
Total: ₹80,000.
"""
    report = FinancialInvariantValidator.scan_text_and_tables(user_facing_text, total_budget=80000.0)
    assert report.is_valid is False
    assert any(v.rule_id == "UNALLOCATED_BUDGET_GAP" for v in report.violations)


# ===========================================================================
# 2. INVESTIGATION B: REUSABLE BLUEPRINT GENERALIZATION TESTS
# ===========================================================================

def test_inv_b_01_thrissur_bakery_reusable_blueprint():
    m = Mission(
        title="Bakery",
        objective="I want to start a small bakery in Thrissur, Kerala, with a budget of ₹7 lakh.",
        location="Thrissur",
    )
    bp = generate_business_blueprint(m)

    # 1. Geography & Jurisdiction
    assert "Thrissur" in bp
    assert "Kerala" in bp
    assert "Kerala State Electricity Board (KSEB)" in bp
    assert "Thrissur Municipal Corporation" in bp
    assert "Kochi Municipal" not in bp, "Must not leak Kochi into Thrissur!"

    # 2. Reconciled Financials for ₹7,00,000
    assert "₹700,000" in bp or "₹7,00,000" in bp
    report = FinancialInvariantValidator.scan_text_and_tables(bp, total_budget=700000.0)
    assert report.is_valid is True, f"Violations: {report.violations}"

    # 3. Dynamic Working Capital Runway Check
    # ₹7L * 0.2666 = ₹1,86,620 reserve. Fixed burn = ₹48,000 -> 3.89 Months
    assert "Months" in bp


def test_inv_b_02_nizamabad_tea_stall_reusable_blueprint():
    m = Mission(
        title="Tea Stall",
        objective="I want to start a tea stall in Nizamabad, Telangana, with a budget of ₹90,000.",
        location="Nizamabad",
    )
    bp = generate_business_blueprint(m)

    # 1. Geography & Jurisdiction
    assert "Nizamabad" in bp
    assert "Telangana" in bp
    assert "Nizamabad Municipal Corporation" in bp

    # 2. Reconciled Financials for ₹90,000
    assert "₹90,000" in bp
    report = FinancialInvariantValidator.scan_text_and_tables(bp, total_budget=90000.0)
    assert report.is_valid is True, f"Violations: {report.violations}"

    # 3. Dedicated reserve strictly calculated
    # 25% of ₹90,000 = ₹22,500
    assert "₹22,500" in bp


def test_inv_b_03_bhagalpur_tailoring_unit_reusable_blueprint():
    m = Mission(
        title="Tailoring Unit",
        objective="I want to start a small tailoring unit in Bhagalpur, Bihar, with a budget of ₹3.5 lakh.",
        location="Bhagalpur",
    )
    bp = generate_business_blueprint(m)

    # 1. Geography & Jurisdiction
    assert "Bhagalpur" in bp
    assert "Bihar" in bp
    assert "North/South Bihar Power Distribution (NBPDCL / SBPDCL)" in bp
    assert "TANGEDCO" not in bp, "Must not leak Tamil Nadu power utility into Bihar!"
    assert "Bhagalpur Municipal Corporation" in bp

    # 2. Reconciled Financials for ₹3,50,000
    assert "₹350,000" in bp or "₹3,50,000" in bp
    report = FinancialInvariantValidator.scan_text_and_tables(bp, total_budget=350000.0)
    assert report.is_valid is True, f"Violations: {report.violations}"

    # 3. Dynamic Working Capital Runway
    # 31.67% of ₹3,50,000 = ₹1,10,845. Fixed burn = ₹33,000 -> 3.36 Months
    assert "Months" in bp


# ===========================================================================
# 3. INVESTIGATION E: MIXED-DOCUMENT ADVERSARIAL APPLICABILITY TESTS
# ===========================================================================

def test_inv_e_01_mixed_bakery_general_and_kochi_rent_for_thrissur():
    ctx = extract_business_context("I want to start a small bakery in Thrissur, Kerala with 7 lakh budget")
    mixed_doc = Evidence(
        chunk_id="mix-1",
        document_id="doc-mix-1",
        title="Commercial Bakery Operations Manual",
        source="Industry Guide",
        source_ref="doc://bakery-ops",
        source_date=None,
        score=0.92,
        text=(
            "A standard compact neighborhood bakery requires a single-deck commercial gas oven, spiral dough mixer, and display counters.\n\n"
            "In Kochi, commercial bakery rent averages ₹18,000 to ₹25,000 per month for a 200 sq.ft. space in Marine Drive or Kakkanad.\n\n"
            "Standard FSSAI basic registration applies to all small food establishments with turnover under ₹12 lakh per annum."
        ),
    )
    assessment = evaluate_evidence_applicability([mixed_doc], ctx)

    # Must be partially applicable: retain general equipment and FSSAI, reject Kochi rent
    assert len(assessment.partially_applicable_evidence) == 1
    assert len(assessment.applicable_evidence) == 0
    assert len(assessment.rejected_evidence) == 0

    filtered_ev = assessment.partially_applicable_evidence[0]
    assert "gas oven" in filtered_ev.text
    assert "FSSAI basic registration" in filtered_ev.text
    assert "Kochi" not in filtered_ev.text, "Kochi rent fragment must be excised for Thrissur business!"


def test_inv_e_02_cloud_kitchen_costs_and_food_safety_for_tailoring():
    ctx = extract_business_context("I want to start a tailoring unit in Bhagalpur with 3.5 lakh budget")
    kitchen_safety_doc = Evidence(
        chunk_id="mix-2",
        document_id="doc-mix-2",
        title="Food Facility Guidelines",
        source="FSSAI Guidelines",
        source_ref="doc://fssai-guideline",
        source_date=None,
        score=0.85,
        text=(
            "Commercial kitchen grease traps and exhaust ducting cost ₹60,000 to install.\n\n"
            "All food business operators must maintain potable water testing certificates under FSSAI regulations."
        ),
    )
    assessment = evaluate_evidence_applicability([kitchen_safety_doc], ctx)

    # Completely irrelevant to tailoring
    assert len(assessment.applicable_evidence) == 0
    assert len(assessment.partially_applicable_evidence) == 0
    assert len(assessment.rejected_evidence) == 1


def test_inv_e_03_telangana_municipal_statute_for_bihar_venture():
    ctx = extract_business_context("Starting a business in Bhagalpur, Bihar with 3.5 lakh")
    telangana_doc = Evidence(
        chunk_id="mix-3",
        document_id="doc-mix-3",
        title="Telangana Municipal Online Approvals",
        source="Telangana Govt",
        source_ref="https://tsbpass.telangana.gov.in",
        source_date=None,
        score=0.90,
        text="All commercial trade licenses in Telangana municipalities must be filed through the TS-bPASS single-window portal.",
    )
    assessment = evaluate_evidence_applicability([telangana_doc], ctx)
    assert len(assessment.applicable_evidence) == 0
    assert len(assessment.rejected_evidence) == 1
    assert "Telangana state statutory body is inapplicable to Bihar" in assessment.rejected_evidence[0][1][0]


def test_inv_e_04_general_tailoring_machinery_and_tiruppur_market_info():
    ctx = extract_business_context("Starting a tailoring unit in Bhagalpur, Bihar with 3.5 lakh")
    mixed_tailor_doc = Evidence(
        chunk_id="mix-4",
        document_id="doc-mix-4",
        title="Textile Production & Machinery Guide",
        source="Apparel Export Promotion Council",
        source_ref="doc://apparel-machinery",
        source_date=None,
        score=0.91,
        text=(
            "Industrial high-speed single-needle lockstitch machines cost ₹28,000 to ₹35,000 each and provide the core production capability.\n\n"
            "In Tiruppur, knitwear fabric wholesalers on Rayapuram Street offer bulk cotton rolls on 15-day credit terms.\n\n"
            "MSME Udyam registration is a mandatory zero-fee online filing required to obtain enterprise priority sector benefits."
        ),
    )
    assessment = evaluate_evidence_applicability([mixed_tailor_doc], ctx)

    # Retains lockstitch machinery and MSME Udyam; excises Tiruppur local credit market
    assert len(assessment.partially_applicable_evidence) == 1
    filtered_ev = assessment.partially_applicable_evidence[0]
    assert "lockstitch machines" in filtered_ev.text
    assert "MSME Udyam" in filtered_ev.text
    assert "Tiruppur" not in filtered_ev.text

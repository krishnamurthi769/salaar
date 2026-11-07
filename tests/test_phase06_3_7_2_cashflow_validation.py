"""Phase 06.3.7.2 Financial Closure, Cash-Flow Integrity & Generalization Validation Test Suite.

Verifies:
1. Narrative runway deficit invariant detection (catching Thrissur 1.5L vs 2.1L burn).
2. Month-by-month deterministic cash flow waterfall and liquidity verification.
3. Jurisdictional resolution across 7 distinct geographical categories without state borrowing.
4. Structured regulatory evidence matrix with verified vs unverified distinctions.
5. Adversarial mixed-document fragment applicability (preserving national/conditional exemptions, excising outdated fee schedules).
6. Business model generalization on unseen business types with NO template (Hydroponic farm in Nashik).
"""
import pytest
from apps.missions.models import Mission
from apps.missions.engine import (
    generate_business_blueprint,
    resolve_jurisdiction,
    build_regulatory_matrix,
    allocate_proportional_budget,
)
from apps.ops.financial_invariants import (
    FinancialInvariantValidator,
    build_monthly_cash_flow_projection,
    extract_runway_and_burn_metrics,
    parse_budget_allocations,
)
from apps.pipeline.business_context import extract_business_context
from apps.knowledge.retrieval import Evidence
from apps.knowledge.applicability import evaluate_evidence_applicability, ApplicabilityStatus


@pytest.mark.django_db
def test_thrissur_narrative_runway_deficit_detection():
    """Verify that the validator flags the Thrissur runway contradiction from actual narrative text."""
    thrissur_narrative = """
    SALAAR

    Open with a one-sentence answer in plain words. No preamble, no "great question".

    You can launch a bakery in Thrissur for ₹7 lakh, but your monthly burn will exceed revenue for the first 2–3 months; you need to raise working capital or delay full staffing until Month 3.

    Setup Costs

    Equipment & Interiors: ₹3.5 lakh — ovens, mixers, display counters, basic signage, and painting.
    Licenses & Registration: ₹40,000 — FSSAI registration, trade license, GST enrollment, and fire safety clearance.
    Initial Inventory & Packaging: ₹80,000 — raw materials, packaging boxes, and labels for the first 30 days.
    Technology & Deposits: ₹40,000 — billing software, POS, and advance rent for 2 months.
    Total Setup: ₹5.1 lakh (cited: [1], [2], [3]).

    Working Capital

    Keep ₹1.5 lakh aside for the first 4 months of operations before revenue stabilizes.
    This covers rent, salaries, and utilities while you build daily sales.

    Monthly Expenses

    Rent: ₹25,000–₹35,000 for a small 400–600 sq ft shop in Thrissur.
    Staff: ₹60,000–₹80,000 (1 baker, 1 helper, 1 sales/delivery person).
    Raw Materials: ₹70,000–₹90,000.
    Utilities & Commission: ₹15,000–₹20,000.
    Total Monthly Burn: ₹1.7–₹2.1 lakh.
    """

    report = FinancialInvariantValidator.scan_text_and_tables(thrissur_narrative, total_budget=700000.0)
    assert report.is_valid is False, "Must fail validation due to runway deficit and unallocated gap!"

    rule_ids = [v.rule_id for v in report.violations]
    assert "WORKING_CAPITAL_RUNWAY_DEFICIT" in rule_ids, "Validator must catch working capital runway deficit in narrative!"

    wc_viol = next(v for v in report.violations if v.rule_id == "WORKING_CAPITAL_RUNWAY_DEFICIT")
    assert "0.71" in wc_viol.description or "covers only" in wc_viol.description
    assert "4.0 months" in wc_viol.description


def test_cash_flow_projection_waterfall_insolvency_detection():
    """Verify that build_monthly_cash_flow_projection detects Month 2 cash exhaustion for Thrissur assumptions."""
    waterfall = build_monthly_cash_flow_projection(
        initial_capital=700000.0,
        setup_investment=510000.0,
        working_capital_reserve=150000.0,
        monthly_fixed_overhead=110000.0,
        monthly_variable_expenses=80000.0,
        monthly_collections=[60000.0, 120000.0, 200000.0],
        contingency_rate=0.05,
    )

    assert waterfall.is_solvent is False, "Must detect that cash goes negative!"
    assert waterfall.depletion_month == 2, "Cash is depleted in Month 2!"
    assert waterfall.min_cash_balance < 0, "Minimum cash balance must be negative!"
    assert len(waterfall.steps) == 3


def test_jurisdiction_resolution_across_seven_geography_types():
    """Verify robust jurisdictional resolution and disclosure across diverse Indian geographies."""
    # 1. Tier-2/3 City (Kerala)
    kerala_res = resolve_jurisdiction("Thrissur", "Kerala")
    assert kerala_res["jurisdiction_status"] == "VERIFIED"
    assert "KSEB" in kerala_res["discom"]
    assert "Thrissur Municipal Corporation" in kerala_res["municipal_authority"]
    assert len(kerala_res["uncertainty_disclosures"]) == 0

    # 2. Tier-3 City (Telangana)
    telangana_res = resolve_jurisdiction("Nizamabad", "Telangana")
    assert telangana_res["jurisdiction_status"] == "VERIFIED"
    assert "TSNPDCL" in telangana_res["discom"]
    assert "Nizamabad Municipal Corporation" in telangana_res["municipal_authority"]

    # 3. Tier-2 City (Bihar)
    bihar_res = resolve_jurisdiction("Bhagalpur", "Bihar")
    assert bihar_res["jurisdiction_status"] == "VERIFIED"
    assert "SBPDCL" in bihar_res["discom"]
    assert "Bhagalpur Municipal Corporation" in bihar_res["municipal_authority"]

    # 4. Western Industrial Centre (Maharashtra)
    maha_res = resolve_jurisdiction("Nashik", "Maharashtra")
    assert maha_res["jurisdiction_status"] == "VERIFIED"
    assert "MSEDCL" in maha_res["discom"]
    assert "Nashik Municipal Corporation" in maha_res["municipal_authority"]

    # 5. District-Level Location
    dist_res = resolve_jurisdiction("Wayanad District", "Kerala")
    assert dist_res["jurisdiction_status"] == "DISTRICT_MAPPED"
    assert "Grama Panchayat" in dist_res["municipal_authority"]
    assert len(dist_res["uncertainty_disclosures"]) > 0
    assert "District-level jurisdiction" in dist_res["uncertainty_disclosures"][0]

    # 6. Locality Within a Metro
    loc_res = resolve_jurisdiction("Indiranagar", "Karnataka")
    assert loc_res["jurisdiction_status"] == "LOCALITY_MAPPED"
    assert "BBMP" in loc_res["municipal_authority"]
    assert "BESCOM" in loc_res["discom"]
    assert "Locality mapped" in loc_res["uncertainty_disclosures"][0]

    # 7. Ambiguous Multi-State City (Rampur)
    amb_res = resolve_jurisdiction("Rampur", None)
    assert amb_res["jurisdiction_status"] == "AMBIGUOUS"
    assert "Requires State Clarification" in amb_res["discom"]
    assert "Ambiguous location" in amb_res["uncertainty_disclosures"][0]

    # 8. Unrecognized Territory (Atlantis)
    unrec_res = resolve_jurisdiction("Atlantis", None)
    assert unrec_res["jurisdiction_status"] == "UNRECOGNIZED"
    assert "Unverified" in unrec_res["municipal_authority"]
    assert "not recognized as a valid Indian municipality" in unrec_res["uncertainty_disclosures"][0]


def test_regulatory_matrix_distinctions():
    """Verify that build_regulatory_matrix distinguishes authority, legislation, category, geography, date, source, and verified status."""
    jur = resolve_jurisdiction("Nashik", "Maharashtra")
    matrix = build_regulatory_matrix("agriculture", "farming_processing", jur)

    assert len(matrix) >= 5
    req_names = [r["requirement"] for r in matrix]
    assert any("MSME" in n for n in req_names)
    assert any("Municipal" in n for n in req_names)
    assert any("Power" in n for n in req_names)
    assert any("GST" in n for n in req_names)

    for item in matrix:
        assert item["authority"], "Authority must be specified"
        assert item["legislation"], "Legislation must be specified"
        assert item["category_applicability"], "Category applicability must be specified"
        assert item["geography"], "Geography must be specified"
        assert item["official_source"].startswith("http"), "Official source must be a valid portal URL"
        assert isinstance(item["is_verified"], bool)


@pytest.mark.django_db
def test_unseen_business_type_hydroponic_farm_in_nashik():
    """Verify that a business with NO template (Hydroponic farm in Nashik, ₹10 Lakh) produces a fully reconciled plan."""
    m = Mission(
        title="Hydroponic Farm",
        objective="I want to start a commercial hydroponic farm in Nashik with a budget of ₹10 lakh.",
        location="Nashik",
    )

    bp = generate_business_blueprint(m)

    # 1. Geographic & Utility Grounding
    assert "Nashik" in bp
    assert "Maharashtra State Electricity Distribution (MSEDCL)" in bp
    assert "Nashik Municipal Corporation (NMC) Trade Permit" in bp
    assert "TANGEDCO" not in bp, "Must not leak Tamil Nadu into Nashik!"
    assert "KSEB" not in bp, "Must not leak Kerala into Nashik!"

    # 2. Financial Closure (₹10,00,000)
    assert "₹1,000,000" in bp or "₹10,00,000" in bp
    assert "100% Reconciled" in bp

    # 3. Cash Flow Waterfall & Runway
    assert "90-Day Cash Flow Waterfall Projection" in bp
    assert "Month 1" in bp and "Month 2" in bp and "Month 3" in bp
    assert "Working Capital Runway Check" in bp

    # 4. Strict Financial Invariant Validation
    report = FinancialInvariantValidator.scan_text_and_tables(bp, total_budget=1000000.0)
    assert report.is_valid is True, f"Violations: {report.violations}"
    assert len(report.violations) == 0


def test_adversarial_mixed_document_with_outdated_fee_and_conditional_exemption():
    """Verify fragment-level filtering keeps valid national law and conditional exemptions while excising outdated fee schedules."""
    text = (
        "National Statutory Law:\n\n"
        "Under the Central Goods and Services Tax Act 2017, micro-businesses with annual turnover "
        "under ₹40 Lakh for goods (₹20 Lakh for services) are conditionally exempt from mandatory GSTIN registration.\n\n"
        "Outdated Municipal Fee Schedule:\n\n"
        "Prior to 2020 fee schedule for municipal trade permit in Greater Hyderabad was fixed at ₹1,500 under repealed fee structure.\n\n"
        "Local Chennai Wholesaler Credit Terms:\n\n"
        "In Chennai George Town market, cotton fabric wholesalers offer 45-day credit terms on bulk roll orders."
    )

    ev = Evidence(
        chunk_id="mixed-adv-01",
        document_id="doc-adv-01",
        title="Regulatory & Market Handbook 2026",
        source="Statutory Digest",
        source_ref="digest",
        source_date=None,
        score=0.95,
        text=text,
    )

    ctx = extract_business_context("I want to start a tailoring unit in Bhagalpur, Bihar with a budget of ₹3.5 lakh.")
    assessment = evaluate_evidence_applicability([ev], ctx)

    eval_item = assessment.evaluations[0]
    # Fragment-level verification
    assert len(eval_item.applicable_fragments) >= 1
    assert any("Central Goods and Services Tax Act 2017" in f for f in eval_item.applicable_fragments)
    assert any("conditionally exempt" in f for f in eval_item.applicable_fragments)

    # Excluded fragments verification
    rejected_reasons_str = " ".join(eval_item.rejection_reasons)
    assert "Outdated fee schedule" in rejected_reasons_str
    assert "Chennai" in rejected_reasons_str


@pytest.mark.django_db
def test_all_three_financial_cases_reconciled():
    """Re-verify Thrissur bakery, Nizamabad tea stall, and Bhagalpur tailoring blueprints for 100% mathematical closure."""
    cases = [
        ("Bakery", "I want to start a small bakery in Thrissur, Kerala, with a budget of ₹7 lakh.", "Thrissur", 700000.0),
        ("Tea Stall", "I want to start a tea stall in Nizamabad, Telangana, with a budget of ₹90,000.", "Nizamabad", 90000.0),
        ("Tailoring Unit", "I want to start a small tailoring unit in Bhagalpur, Bihar, with a budget of ₹3.5 lakh.", "Bhagalpur", 350000.0),
    ]

    for title, objective, loc, budget in cases:
        m = Mission(title=title, objective=objective, location=loc)
        bp = generate_business_blueprint(m)
        report = FinancialInvariantValidator.scan_text_and_tables(bp, total_budget=budget)
        assert report.is_valid is True, f"Failed for {title} in {loc}: {report.violations}"
        assert len(report.violations) == 0

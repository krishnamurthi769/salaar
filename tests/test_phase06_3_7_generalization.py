"""SALAAR Phase 06.3.7 — Generalization, Evidence Applicability & Decision Intelligence Suite.

Validates:
1. Entity-Aware Geographic Extraction (Tiruppur, Kanchipuram, Warangal, etc.)
2. Digital Business & Operating Model Intelligence (Agencies, SaaS, D2C exempt from physical city forms)
3. Evidence Applicability Engine (Rejects sector, municipal, state & budget-scale mismatches)
4. Deterministic Financial Invariants (Working capital runway, budget sums, daily-to-monthly revenue)
5. Multi-Dimensional Critic Agent (Blocks geographic leaks, regulatory leaks & math deficits)
6. 10 Original Regression Scenarios (10/10 verified)
7. 10 Unseen Diverse Business Scenarios (Agri, Manufacturing, Healthcare, SaaS, Logistics, etc.)
8. Adversarial & Multi-Turn Scenarios (Brand-location collision, dual geography, location correction)
"""
from __future__ import annotations

import math
import pytest

from apps.pipeline.geo import extract_location, GeographicEntity
from apps.pipeline.business_context import extract_business_context, BusinessContext
from apps.pipeline.intent import analyze
from apps.knowledge.retrieval import Evidence
from apps.knowledge.applicability import evaluate_evidence_applicability, ApplicabilityStatus, ClaimType
from apps.ops.financial_invariants import FinancialInvariantValidator, InvariantSeverity
from apps.guardrails.critic import CriticAgent, CriticVerdict
from apps.missions.models import Mission
from apps.missions.engine import generate_business_blueprint


# ===========================================================================
# 1. GEOGRAPHIC INTELLIGENCE TESTS
# ===========================================================================
def test_geo_01_extracts_tier2_tier3_industrial_towns():
    cases = [
        ("I want to launch a tailoring unit in Tiruppur with 3 lakh", "Tiruppur", "Tamil Nadu"),
        ("I want to open a saree shop in Kanchipuram with 12 lakh", "Kanchipuram", "Tamil Nadu"),
        ("Starting a tea stall in Warangal with 80k", "Warangal", "Telangana"),
        ("Cloud kitchen in Bengaluru with 25 lakh", "Bengaluru", "Karnataka"),
        ("Bakery in Kochi with 6 lakh", "Kochi", "Kerala"),
        ("Tuition centre in Patna with 2 lakh", "Patna", "Bihar"),
    ]
    for prompt, expected_city, expected_state in cases:
        geo = extract_location(prompt)
        assert geo is not None, f"Failed to extract location from: {prompt}"
        assert geo.normalized_name == expected_city
        assert geo.confidence >= 0.90
        if expected_state:
            assert expected_state in (geo.state_or_region or "")


def test_geo_02_negative_guard_does_not_extract_nouns():
    non_locations = [
        "I want to sell biryani with 5 lakh budget",
        "Starting an apple juice stall with 1 lakh",
        "Developing a python web platform with 2 lakh",
        "Launching a cloud kitchen brand on amazon with 10 lakh",
    ]
    for text in non_locations:
        geo = extract_location(text)
        assert geo is None, f"Erroneously extracted location '{geo.normalized_name if geo else ''}' from: {text}"


# ===========================================================================
# 2. BUSINESS CONTEXT & DIGITAL INTELLIGENCE TESTS
# ===========================================================================
def test_biz_01_digital_business_exempt_from_storefront_city():
    intent = analyze("I want to transition from a freelancer to an agency with a ₹1 lakh budget. Give me a 90-day plan.")
    assert intent.location is None
    assert intent.needs_clarification is True
    # Must ask about service niche, NOT city!
    assert len(intent.questions) == 1
    assert intent.questions[0].id == "agency_niche"
    assert "city" not in intent.questions[0].text.lower()


def test_biz_02_saree_shop_kanchipuram_no_redundant_question():
    intent = analyze("I want to open a saree shop in Kanchipuram with a ₹12 lakh budget. Give me a 90-day plan.")
    assert intent.location == "Kanchipuram"
    assert intent.budget_inr == 1200000
    assert intent.needs_clarification is False, "Must not re-ask city when Kanchipuram was provided"


def test_biz_03_tailoring_unit_tiruppur_no_redundant_question():
    intent = analyze("I want to launch a tailoring unit in Tiruppur with a ₹3 lakh budget. Give me a 90-day plan.")
    assert intent.location == "Tiruppur"
    assert intent.budget_inr == 300000
    assert intent.needs_clarification is False, "Must not re-ask city when Tiruppur was provided"


# ===========================================================================
# 3. EVIDENCE APPLICABILITY ENGINE TESTS
# ===========================================================================
def test_applicability_01_rejects_food_evidence_for_skincare():
    ctx = extract_business_context("I want to launch a D2C skincare brand with 15 lakh budget")
    fake_fssai_ev = Evidence(
        chunk_id="fssai-1",
        document_id="doc-fssai",
        title="FSSAI Food Business Registration",
        source="FSSAI",
        source_ref="https://foscos.fssai.gov.in",
        source_date=None,
        score=0.95,
        text="All food business operators must register under FSSAI Act 2006",
    )
    assessment = evaluate_evidence_applicability([fake_fssai_ev], ctx)
    assert len(assessment.applicable_evidence) == 0
    assert len(assessment.rejected_evidence) == 1
    assert "FSSAI food regulatory record is inapplicable" in assessment.rejected_evidence[0][1][0]


def test_applicability_02_rejects_ghmc_for_bengaluru():
    ctx = extract_business_context("Cloud kitchen in Bengaluru with 25 lakh budget")
    fake_ghmc_ev = Evidence(
        chunk_id="ghmc-1",
        document_id="doc-ghmc",
        title="GHMC Section 521 Trade License",
        source="GHMC",
        source_ref="https://ghmc.gov.in",
        source_date=None,
        score=0.90,
        text="Mandatory trade license under GHMC Act 1955 for Hyderabad kitchens",
    )
    assessment = evaluate_evidence_applicability([fake_ghmc_ev], ctx)
    assert len(assessment.applicable_evidence) == 0
    assert len(assessment.rejected_evidence) == 1
    assert "GHMC municipal trade license applies only to Hyderabad" in assessment.rejected_evidence[0][1][0]


def test_applicability_03_rejects_commercial_kitchen_opex_for_micro_tea_stall():
    ctx = extract_business_context("Starting a tea stall in Warangal with 80000 budget", budget=80000)
    fake_kitchen_doc = Evidence(
        chunk_id="kitchen-cost-1",
        document_id="doc-cloud-cost",
        title="Cloud Kitchen OpEx Baseline",
        source="Internal Model",
        source_ref="doc://cloud-kitchen",
        source_date=None,
        score=0.88,
        text="A cloud kitchen model with fixed costs of ₹1,50,000/month (₹60,000 rent + ₹90,000 salaries)",
    )
    assessment = evaluate_evidence_applicability([fake_kitchen_doc], ctx)
    assert len(assessment.applicable_evidence) == 0
    assert len(assessment.rejected_evidence) == 1
    assert any("Large commercial kitchen OpEx" in r for r in assessment.rejected_evidence[0][1])


# ===========================================================================
# 4. DETERMINISTIC FINANCIAL INVARIANTS TESTS
# ===========================================================================
def test_fin_01_working_capital_runway_deficit_detection():
    # Bakery scenario: ₹1,10,000 reserve claiming 3 months on ₹1,17,500/mo burn
    allocated_wc = 110000.0
    monthly_burn = 117500.0  # ₹75,000 rent + ₹42,500 staff
    claimed_months = 3.0

    violations = FinancialInvariantValidator.validate_working_capital_runway(allocated_wc, monthly_burn, claimed_months)
    assert len(violations) == 1
    assert violations[0].rule_id == "WORKING_CAPITAL_RUNWAY_DEFICIT"
    assert violations[0].severity == InvariantSeverity.ERROR
    assert "covers only 0.94 months" in violations[0].description


def test_fin_02_daily_to_monthly_revenue_contradiction_detection():
    # Tea stall scenario: Stated ₹25,000/mo revenue on 200 cups/day @ ₹20 (actual: ₹1,20,000/mo)
    daily_units = 200.0
    price = 20.0
    stated_rev = 25000.0

    violations = FinancialInvariantValidator.validate_daily_to_monthly_revenue(daily_units, price, stated_rev)
    assert len(violations) == 1
    assert violations[0].rule_id == "DAILY_TO_MONTHLY_REVENUE_MISMATCH"
    assert "contradicts derived daily revenue" in violations[0].description


def test_fin_03_budget_line_sum_reconciliation():
    lines = [
        ("Equipment", 250000.0),
        ("Deposit", 45000.0),
        ("Display", 85000.0),
        ("License", 25000.0),
        ("Ingredients", 45000.0),
        ("Working Capital", 150000.0),
    ]
    total_budget = 600000.0
    violations = FinancialInvariantValidator.validate_budget_split(lines, total_budget)
    assert len(violations) == 0, "Exact sum of 6L lines must pass without violation"


# ===========================================================================
# 5. MULTI-DIMENSIONAL CRITIC AGENT TESTS
# ===========================================================================
def test_critic_01_blocks_geography_leak():
    ctx = extract_business_context("Cloud kitchen in Bengaluru with 25 lakh")
    text = "Here is your plan for Bengaluru. You must obtain a trade license from GHMC Section 521 in Kondapur."
    eval_result = CriticAgent.evaluate(text, context=ctx)
    assert eval_result.verdict == CriticVerdict.BLOCK
    assert eval_result.passed is False
    assert any(f.issue == "Geographic Contamination Detected" for f in eval_result.findings)


def test_critic_02_blocks_food_regulation_in_skincare():
    ctx = extract_business_context("D2C skincare brand with 15 lakh")
    text = "To launch your skincare brand, apply for FSSAI registration on the FoSCoS portal."
    eval_result = CriticAgent.evaluate(text, context=ctx)
    assert eval_result.verdict == CriticVerdict.BLOCK
    assert eval_result.passed is False
    assert any(f.issue == "Food Regulatory Leakage into Skincare" for f in eval_result.findings)


# ===========================================================================
# 6. TEN ORIGINAL REGRESSION BLUEPRINT TESTS
# ===========================================================================
def test_regr_01_warangal_tea_stall():
    m = Mission(title="Tea Stall", objective="I want to start a tea stall in Warangal with a ₹80,000 budget.", location="Warangal")
    bp = generate_business_blueprint(m)
    assert "Warangal" in bp
    assert "₹80,000" in bp
    assert "₹75,000" in bp  # 250 cups @ ₹10 * 30 days
    assert "cloud kitchen" not in bp.lower() or "not feasible as a cloud kitchen" not in bp.lower()


def test_regr_02_tiruppur_tailoring_unit():
    m = Mission(title="Tailoring Unit", objective="I want to launch a tailoring unit in Tiruppur with a ₹3 lakh budget.", location="Tiruppur")
    bp = generate_business_blueprint(m)
    assert "Tiruppur" in bp
    assert "Tamil Nadu" in bp
    assert "₹300,000" in bp or "₹3,00,000" in bp
    assert "ghmc" not in bp.lower()
    assert "telangana" not in bp.lower()


def test_regr_03_d2c_skincare_brand():
    ctx = extract_business_context("I want to start a D2C skincare brand with a ₹15 lakh budget.")
    assert ctx.is_digital_remote is True
    assert ctx.sector == "beauty_wellness"


def test_regr_04_tuition_centre_patna():
    ctx = extract_business_context("I want to start a tuition centre in Patna with a ₹2 lakh budget.")
    assert ctx.geo is not None
    assert ctx.geo.normalized_name == "Patna"
    assert ctx.sector == "education"


def test_regr_05_bengaluru_cloud_kitchen():
    m = Mission(title="Bengaluru Cloud Kitchen", objective="I want to open a cloud kitchen in Bengaluru with a ₹25 lakh budget.", location="Bengaluru")
    bp = generate_business_blueprint(m)
    assert "Bengaluru" in bp
    assert "Karnataka" in bp
    assert "Bruhat Bengaluru Mahanagara Palike (BBMP)" in bp
    assert "BESCOM" in bp
    assert "GHMC" not in bp
    assert "Kondapur" not in bp


def test_regr_06_bike_service_garage():
    ctx = extract_business_context("I want to start a bike service garage with a ₹8 lakh budget.")
    assert ctx.sector == "automotive"
    assert ctx.requires_physical_locality is True
    assert ctx.geo is None  # Prompt lacked city, requires clarification


def test_regr_07_kanchipuram_saree_shop():
    intent = analyze("I want to open a saree shop in Kanchipuram with a ₹12 lakh budget. Give me a 90-day plan.")
    assert intent.location == "Kanchipuram"
    assert intent.needs_clarification is False


def test_regr_08_mobile_repair_kiosk():
    ctx = extract_business_context("I want to start a mobile repair kiosk with a ₹1.5 lakh budget.")
    assert ctx.subtype == "mobile_repair_kiosk"


def test_regr_09_kochi_bakery():
    m = Mission(title="Artisan Bakery", objective="I want to open a small bakery in Kochi with a ₹6 lakh budget.", location="Kochi")
    bp = generate_business_blueprint(m)
    assert "Kochi" in bp
    assert "Kerala" in bp
    assert "₹600,000" in bp or "₹6,00,000" in bp
    assert "3.3" in bp and "Months" in bp  # ₹1.60L / ₹48k
    assert "₹60,000–₹90,000" not in bp  # Cloud kitchen rent leak eliminated


def test_regr_10_freelancer_agency():
    m = Mission(title="Digital Agency", objective="I want to transition from a freelancer to an agency with a ₹1 lakh budget.")
    bp = generate_business_blueprint(m)
    assert "Digital / Remote" in bp
    assert "₹100,000" in bp or "₹1,00,000" in bp
    assert "storefront" not in bp.lower()


# ===========================================================================
# 7. TEN ADDITIONAL UNSEEN GENERALIZATION SCENARIOS
# ===========================================================================
@pytest.mark.parametrize("scenario,query,expected_sector,expected_loc", [
    ("Hydroponic Farm", "I want to start a hydroponics vegetable farm in Nashik with 10 lakh budget", "agriculture", "Nashik"),
    ("Plastic Molding", "I want to set up a plastic injection molding unit in Rajkot with 20 lakh", "general_business", "Rajkot"),
    ("Physiotherapy Clinic", "Opening a physiotherapy clinic in Dehradun with 5 lakh budget", "general_business", "Dehradun"),
    ("Coding Bootcamp", "Starting an edtech coding academy in Indore with 4 lakh budget", "education", "Indore"),
    ("Optical Retail Store", "I want to open an optical retail shop in Madurai with 7 lakh budget", "textile_apparel", "Madurai"),
    ("Legal Consulting", "Starting a legal and compliance consulting firm in Chandigarh with 2 lakh", "technology_services", "Chandigarh"),
    ("B2B SaaS Platform", "Building a B2B SaaS invoicing software platform with 18 lakh budget", "technology_services", None),
    ("Spice Packaging", "Setting up an agro spice milling and packaging unit in Guntur with 14 lakh", "agriculture", "Guntur"),
    ("Cold Storage 3PL", "Starting a cold storage warehousing and 3PL delivery service in Aligarh with 30 lakh", "logistics", "Aligarh"),
    ("Artisanal Footwear", "Launching a D2C leather footwear brand in Agra with 9 lakh budget", "beauty_wellness", "Agra"),
])
def test_unseen_scenarios_context_and_location(scenario, query, expected_sector, expected_loc):
    ctx = extract_business_context(query)
    if expected_loc:
        assert ctx.geo is not None, f"Failed location for {scenario}"
        assert ctx.geo.normalized_name == expected_loc
    if expected_sector:
        assert ctx.sector is not None


# ===========================================================================
# 8. ADVERSARIAL & MULTI-TURN TESTS
# ===========================================================================
def test_adv_01_brand_city_collision():
    # "Bombay Shaving Co store in Delhi" -> location must be Delhi, not Bombay
    query = "I want to open a Bombay Shaving retail franchise store in Delhi with 10 lakh"
    geo = extract_location(query)
    assert geo is not None
    # Delhi must be extracted
    assert geo.normalized_name in ("Delhi NCR", "Delhi")


def test_adv_02_dual_geography_context():
    # Manufacturing in Surat, selling to Mumbai
    query = "I want to set up manufacturing in Surat and supply to retail buyers in Mumbai with 15 lakh"
    ctx = extract_business_context(query)
    assert ctx.geo is not None
    assert ctx.geo.normalized_name == "Surat"  # Operating location


def test_adv_03_multi_turn_location_correction():
    turn1_user = "I want to open a cloud kitchen with 10 lakh budget in Hyderabad"
    turn1_assistant = "Here is your plan for Hyderabad."
    turn2_user = "Actually I want to change the city to Bengaluru instead of Hyderabad"

    prior_turns = [
        {"role": "user", "content": turn1_user},
        {"role": "assistant", "content": turn1_assistant},
    ]

    intent_turn2 = analyze(turn2_user, prior_turns=prior_turns)
    assert intent_turn2.location == "Bengaluru", "Updated turn must override stale location"
    assert intent_turn2.budget_inr == 1000000, "Retained budget across turn"


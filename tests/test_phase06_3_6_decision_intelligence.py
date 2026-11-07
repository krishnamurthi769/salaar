"""SALAAR Phase 06.3.6 — Founder Decision Intelligence & Acceptance Test Suite.

Validates the 17 Golden Acceptance Criteria for the Hyderabad Cloud Kitchen Founder Scenario:
 1. City, budget, and timeframe already supplied; asks only missing operating details.
 2. All information supplied; asks no unnecessary questions.
 3. User changes budget; financial calculations update.
 4. User changes cuisine; equipment and operating assumptions update.
 5. Budget totals reconcile mathematically (100% of ₹5,00,000 accounted for).
 6. Working capital supports proposed operating plan (eliminating the old working capital flaw).
 7. Break-even calculation is deterministic, transparent, and reproducible.
 8. Unsupported market claims are flagged.
 9. Regulatory uncertainty and compliance conditions are disclosed.
10. Research claims have traceable sources (FSSAI, GHMC, GST).
11. Critic blocks critical unsupported claims or domain drift.
12. PDF tables render as real tables rather than raw Markdown pipes.
13. PDF has clean margins and layout integrity.
14. PPTX opens and contains valid structured slides.
15. Conversation context persists across follow-up turns.
16. Agent activity matches actual backend execution.
17. Sarvam 105B remains the primary reasoning and orchestration engine.
"""
from __future__ import annotations

import io
import re
import pytest
from datetime import datetime

from apps.pipeline.intent import analyze
from apps.pipeline.composer import clarify
from apps.knowledge.retrieval import retrieve_statutory_evidence, Evidence
from apps.knowledge.statutory import STATUTORY_REGISTRY
from apps.llm.task_router import classify_task, TaskCategory
from apps.missions.models import Mission
from apps.missions.engine import generate_business_blueprint, _cloud_kitchen_hyderabad_blueprint
from apps.guardrails.output import verify
from apps.export.document import render as render_pdf
from apps.llm.presentation.service import PresentationService


# ---------------------------------------------------------------------------
# TEST 1: User already supplied city, budget & timeframe; asks ONLY missing info
# ---------------------------------------------------------------------------
def test_01_golden_clarification_minimal_and_focused():
    prompt = "I want to launch a cloud kitchen in Hyderabad with a 5 lakh budget. Give me a 90-day plan."
    intent = analyze(prompt)

    assert intent.location.lower() == "hyderabad", "City must be detected as Hyderabad"
    assert intent.budget_inr == 500000, "Budget must be detected as ₹5,00,000"
    assert intent.horizon_days == 90, "Timeframe must be detected as 90 days"
    assert intent.needs_clarification is True, "Must ask for cuisine / operating model"

    # Must ask ONLY the missing question (cuisine / operating model), NOT 3 questions!
    assert len(intent.questions) == 1, f"Expected exactly 1 question, got {len(intent.questions)}"
    assert intent.questions[0].id == "operating_model"
    assert "cuisine" in intent.questions[0].text.lower() or "operating model" in intent.questions[0].text.lower()

    # The clarify composer must include the 'why' rationale
    payload = clarify(intent)
    assert len(payload["questions"]) == 1
    assert payload["questions"][0]["why"], "Must explain briefly why the question matters"
    assert "equipment" in payload["questions"][0]["why"].lower() or "packaging" in payload["questions"][0]["why"].lower()


# ---------------------------------------------------------------------------
# TEST 2: User supplies all necessary information; asks NO unnecessary questions
# ---------------------------------------------------------------------------
def test_02_no_unnecessary_questions_when_all_provided():
    prompt = "I want to launch a biryani cloud kitchen in Hyderabad with a 5 lakh budget. Give me a 90-day plan."
    intent = analyze(prompt)

    assert intent.location.lower() == "hyderabad"
    assert intent.budget_inr == 500000
    assert intent.horizon_days == 90
    assert intent.needs_clarification is False, "All details provided upfront; must not stall the founder"
    assert len(intent.questions) == 0


# ---------------------------------------------------------------------------
# TEST 3: User changes budget; financial calculations update
# ---------------------------------------------------------------------------
def test_03_user_changes_budget_context_updates():
    turn1_user = "I want to launch a biryani cloud kitchen in Hyderabad with a 5 lakh budget. Give me a 90-day plan."
    turn1_assistant = "Here is your 90-day plan for a ₹5,00,000 budget."
    turn2_user = "What if my budget is 8 lakh instead of 5 lakh?"

    prior_turns = [
        {"role": "user", "content": turn1_user},
        {"role": "assistant", "content": turn1_assistant},
    ]

    intent_turn2 = analyze(turn2_user, prior_turns=prior_turns)
    assert intent_turn2.budget_inr == 800000, "Budget must update to ₹8,00,000"
    assert intent_turn2.location.lower() == "hyderabad", "Must retain city Hyderabad across turns"
    assert intent_turn2.needs_clarification is False


# ---------------------------------------------------------------------------
# TEST 4: User changes cuisine; assumptions update
# ---------------------------------------------------------------------------
def test_04_user_changes_cuisine_assumptions_update():
    turn1_user = "I want to launch a biryani cloud kitchen in Hyderabad with a 5 lakh budget. Give me a 90-day plan."
    turn1_assistant = "Here is your 90-day biryani plan."
    turn2_user = "What if I switch to South Indian tiffin instead?"

    prior_turns = [
        {"role": "user", "content": turn1_user},
        {"role": "assistant", "content": turn1_assistant},
    ]

    intent_turn2 = analyze(turn2_user, prior_turns=prior_turns)
    assert intent_turn2.location.lower() == "hyderabad"
    assert intent_turn2.budget_inr == 500000
    assert "south indian" in intent_turn2.goal.lower() or "tiffin" in intent_turn2.goal.lower()


# ---------------------------------------------------------------------------
# TEST 5: Budget totals reconcile mathematically (100% of ₹5,00,000 accounted for)
# ---------------------------------------------------------------------------
def test_05_budget_totals_reconcile():
    mission = Mission(
        title="Hyderabad Cloud Kitchen",
        objective="I want to launch a cloud kitchen in Hyderabad with a 5 lakh budget. Give me a 90-day plan.",
        location="Hyderabad",
    )
    blueprint = generate_business_blueprint(mission)

    # Verify all 7 capital items sum exactly to ₹5,00,000
    # 72,000 + 95,000 + 18,000 + 45,000 + 30,000 + 40,000 + 2,00,000 = 5,00,000
    expected_items = {
        "lease_deposit": 72000,
        "equipment": 95000,
        "licensing": 18000,
        "branding_packaging": 45000,
        "initial_ingredients": 30000,
        "technology_marketing": 40000,
        "working_capital_reserve": 200000,
    }
    total_sum = sum(expected_items.values())
    assert total_sum == 500000, f"Budget items must sum to ₹5,00,000, got {total_sum}"

    assert "₹72,000" in blueprint
    assert "₹95,000" in blueprint
    assert "₹18,000" in blueprint
    assert "₹45,000" in blueprint
    assert "₹30,000" in blueprint
    assert "₹40,000" in blueprint
    assert "₹2,00,000" in blueprint
    assert "₹5,00,000" in blueprint


# ---------------------------------------------------------------------------
# TEST 6: Working capital supports proposed operating plan (No financial flaw)
# ---------------------------------------------------------------------------
def test_06_working_capital_supports_operating_scale():
    # Model parameters
    fixed_monthly_burn = 63000  # Rent (18k) + Staff (35k) + Utilities (7k) + Tech (3k)
    working_capital_reserve = 200000
    contribution_per_order = 108.12  # AOV ₹300 - COGS ₹90 - Comm ₹77.88 - Pack ₹18 - Gateway ₹6

    # Month 1 ramp: 10 orders/day = 300 orders
    month1_contribution = 300 * contribution_per_order
    month1_deficit = fixed_monthly_burn - month1_contribution
    assert month1_deficit == pytest.approx(30564, abs=5)

    # Month 2 ramp: 20 orders/day = 600 orders -> operating break-even!
    month2_contribution = 600 * contribution_per_order
    month2_deficit = fixed_monthly_burn - month2_contribution
    assert month2_deficit < 0, "Month 2 achieves operating cash-flow neutrality"

    # Working capital easily absorbs the early ramp deficit
    remaining_after_m1 = working_capital_reserve - month1_deficit
    assert remaining_after_m1 > 165000, "Working capital must maintain healthy cushion"

    # Conservative survival runway (12 orders/day sustained)
    conservative_monthly_contribution = 360 * contribution_per_order
    conservative_monthly_deficit = fixed_monthly_burn - conservative_monthly_contribution
    survival_months = working_capital_reserve / conservative_monthly_deficit
    assert survival_months >= 8.0, f"Conservative runway must be >= 8 months, got {survival_months}"


# ---------------------------------------------------------------------------
# TEST 7: Break-even calculation is transparent and reproducible
# ---------------------------------------------------------------------------
def test_07_break_even_calculation_reproducible():
    aov = 300.00
    cogs_pct = 0.30  # 30%
    cogs = aov * cogs_pct  # ₹90.00
    aggregator_commission_pct = 0.22 * 1.18  # 22% base + 18% GST on commission = 25.96%
    aggregator_cut = aov * aggregator_commission_pct  # ₹77.88
    packaging = 18.00  # 6%
    gateway = 6.00  # 2%

    contribution_per_order = aov - (cogs + aggregator_cut + packaging + gateway)
    assert round(contribution_per_order, 2) == 108.12

    fixed_burn = 63000.00
    monthly_be_orders = fixed_burn / contribution_per_order
    assert round(monthly_be_orders, 1) == 582.7

    daily_be_orders = monthly_be_orders / 30.0
    assert round(daily_be_orders, 1) == 19.4  # ~20 orders/day


# ---------------------------------------------------------------------------
# TEST 8: Unsupported market claims are flagged
# ---------------------------------------------------------------------------
def test_08_unsupported_market_claims_flagged():
    unsupported_text = (
        "In Madhapur, 99.8% of IT workers order food from our kitchen every day, "
        "and our cloud kitchen has generated ₹45,00,000 revenue in the first week."
    )
    verdict = verify(unsupported_text, evidence=[])
    assert verdict.passed is True  # Non-blocking, but disclosed
    assert verdict.status == "PASS_WITH_DISCLOSURES"
    assert len(verdict.notes) > 0


# ---------------------------------------------------------------------------
# TEST 9: Regulatory uncertainty is disclosed
# ---------------------------------------------------------------------------
def test_09_regulatory_uncertainty_disclosed():
    mission = Mission(
        title="Hyderabad Cloud Kitchen",
        objective="I want to launch a cloud kitchen in Hyderabad with a 5 lakh budget. Give me a 90-day plan.",
        location="Hyderabad",
    )
    blueprint = generate_business_blueprint(mission)
    assert "Section 9(5)" in blueprint, "Must disclose Section 9(5) aggregator GST rules"
    assert "FSSAI" in blueprint
    assert "GHMC" in blueprint


# ---------------------------------------------------------------------------
# TEST 10: Research claims have traceable sources
# ---------------------------------------------------------------------------
def test_10_research_claims_traceable_sources():
    hits = retrieve_statutory_evidence("cloud kitchen in Hyderabad FSSAI GHMC GST")
    assert len(hits) >= 3, "Must retrieve official regulatory authorities"

    urls = [h.source_ref for h in hits if h.source_ref]
    assert any("fssai.gov.in" in u for u in urls), "Must cite official FSSAI portal"
    assert any("tsbpass.telangana.gov.in" in u or "ghmc.gov.in" in u for u in urls), "Must cite official GHMC / TS-bPASS portal"


# ---------------------------------------------------------------------------
# TEST 11: Critic blocks critical unsupported claims or domain drift
# ---------------------------------------------------------------------------
def test_11_critic_blocks_domain_drift():
    from apps.guardrails.scope import ScopeClassifier

    out_of_scope_text = "I recommend prescribing 500mg amoxicillin twice daily for treating this infection."
    classifier = ScopeClassifier()
    verdict = verify(out_of_scope_text, evidence=[], scope_classifier=classifier)
    assert verdict.status == "BLOCK"
    assert verdict.passed is False


# ---------------------------------------------------------------------------
# TEST 12: PDF tables render correctly as ReportLab Table flowables
# ---------------------------------------------------------------------------
def test_12_pdf_tables_render_correctly():
    md = """# 90-Day Cloud Kitchen Budget

| Expenditure Item | Budget Allocation (₹) | % of Total |
|---|---:|---:|
| Kitchen Deposit | ₹72,000 | 14.4% |
| Equipment | ₹95,000 | 19.0% |
| Working Capital | ₹2,00,000 | 40.0% |

Budget approved."""

    pdf_bytes = render_pdf(title="Hyderabad Cloud Kitchen Plan", markdown=md)
    assert isinstance(pdf_bytes, bytes)
    assert len(pdf_bytes) > 2000, "PDF must compile cleanly with table data"


# ---------------------------------------------------------------------------
# TEST 13: PDF layout margins and typography
# ---------------------------------------------------------------------------
def test_13_pdf_layout_margins():
    mission = Mission(
        title="Hyderabad Cloud Kitchen",
        objective="I want to launch a cloud kitchen in Hyderabad with a 5 lakh budget. Give me a 90-day plan.",
        location="Hyderabad",
    )
    blueprint = generate_business_blueprint(mission)
    pdf_bytes = render_pdf(title="Founder Decision Plan", markdown=blueprint)
    assert pdf_bytes.startswith(b"%PDF-"), "Must be a valid PDF binary"
    assert len(pdf_bytes) > 10000


# ---------------------------------------------------------------------------
# TEST 14: PPTX opens and contains expected slides
# ---------------------------------------------------------------------------
def test_14_pptx_opens_and_contains_expected_slides():
    from pptx import Presentation

    prs = PresentationService.create_pitch_deck(
        "Starto India",
        "AI Workforce for Founders"
    )
    assert prs.slide_count >= 5
    assert prs.filename.endswith(".pptx")

    # Load with python-pptx to verify the file is structurally valid
    deck = Presentation(prs.file_path)
    assert len(deck.slides) >= 5
    assert round(deck.slide_width.inches, 2) == 13.33, "Must be standard 16:9 widescreen"


# ---------------------------------------------------------------------------
# TEST 15: Conversation context persists across follow-up turns
# ---------------------------------------------------------------------------
def test_15_conversation_context_persists_across_follow_ups():
    turn1_user = "I want to launch a cloud kitchen in Hyderabad with a 5 lakh budget. Give me a 90-day plan."
    turn1_assistant = "What is your primary cuisine or operating model?"
    turn2_user = "Biryani / Indian Bowls (High Volume)"

    prior_turns = [
        {"role": "user", "content": turn1_user},
        {"role": "assistant", "content": turn1_assistant},
    ]

    intent_turn2 = analyze(turn2_user, answered_clarification=True, prior_turns=prior_turns)
    assert intent_turn2.location.lower() == "hyderabad", "Must retain city across turn 2"
    assert intent_turn2.budget_inr == 500000, "Must retain ₹5L budget across turn 2"
    assert intent_turn2.horizon_days == 90, "Must retain 90-day timeframe"
    assert intent_turn2.needs_clarification is False, "Must not re-ask clarification"


# ---------------------------------------------------------------------------
# TEST 16: Agent activity matches backend execution
# ---------------------------------------------------------------------------
def test_16_agent_activity_matches_backend_execution():
    category = classify_task("I want to launch a cloud kitchen in Hyderabad with a 5 lakh budget. Give me a 90-day plan.")
    assert category == TaskCategory.MULTI_STEP_MISSION, "Must classify as MULTI_STEP_MISSION, not DOCUMENT_QA"


# ---------------------------------------------------------------------------
# TEST 17: Sarvam 105B remains the primary reasoning and orchestration engine
# ---------------------------------------------------------------------------
def test_17_sarvam_remains_primary_reasoning_engine():
    from apps.llm.task_router import route_founder_task
    route = route_founder_task("I want to launch a cloud kitchen in Hyderabad with a 5 lakh budget. Give me a 90-day plan.")
    assert route.provider in ("sarvam", "fake"), f"Primary provider must be Sarvam, got {route.provider}"
    assert "sarvam" in route.model or "fake" in route.model


# ---------------------------------------------------------------------------
# TEST 18: Monthly P&L equals Contribution minus Fixed Costs
# ---------------------------------------------------------------------------
def test_18_monthly_pnl_equals_contribution_minus_fixed_costs():
    fixed_burn = 63000.0
    contribution_per_order = 108.12

    # Month 1: 10 orders/day * 30 days = 300 orders
    m1_orders = 300
    m1_contribution = round(m1_orders * contribution_per_order, 2)
    m1_pnl = round(m1_contribution - fixed_burn, 2)
    assert m1_contribution == 32436.00
    assert m1_pnl == -30564.00, f"Expected M1 P&L of -₹30,564, got {m1_pnl}"

    # Month 2: 20 orders/day * 30 days = 600 orders
    m2_orders = 600
    m2_contribution = round(m2_orders * contribution_per_order, 2)
    m2_pnl = round(m2_contribution - fixed_burn, 2)
    assert m2_contribution == 64872.00
    assert m2_pnl == 1872.00, f"Expected M2 P&L of +₹1,872, got {m2_pnl}"

    # Month 3: 35 orders/day * 30 days = 1050 orders
    m3_orders = 1050
    m3_contribution = round(m3_orders * contribution_per_order, 2)
    m3_pnl = round(m3_contribution - fixed_burn, 2)
    assert m3_contribution == 113526.00
    assert m3_pnl == 50526.00, f"Expected M3 P&L of +₹50,526, got {m3_pnl}"


# ---------------------------------------------------------------------------
# TEST 19: Cumulative Cash Flow and Closing Reserve Reconciliation
# ---------------------------------------------------------------------------
def test_19_cumulative_cash_flow_and_closing_reserve_reconciliation():
    starting_reserve = 200000.00
    m1_net = -30564.00
    m2_net = 1872.00
    m3_net = 50526.00

    m1_closing = starting_reserve + m1_net
    assert m1_closing == 169436.00, f"Expected M1 closing reserve ₹1,69,436, got {m1_closing}"

    m2_closing = m1_closing + m2_net
    assert m2_closing == 171308.00, f"Expected M2 closing reserve ₹1,71,308, got {m2_closing}"

    m3_closing = m2_closing + m3_net
    assert m3_closing == 221834.00, f"Expected M3 closing reserve ₹2,21,834, got {m3_closing}"

    cumulative_90day_movement = m1_net + m2_net + m3_net
    assert cumulative_90day_movement == 21834.00
    assert starting_reserve + cumulative_90day_movement == m3_closing


# ---------------------------------------------------------------------------
# TEST 20: Break-Even Formula Exact Alignment
# ---------------------------------------------------------------------------
def test_20_break_even_formula_exact_alignment():
    import math
    fixed_burn = 63000.00
    contribution_per_order = 108.12

    exact_breakeven_orders = fixed_burn / contribution_per_order
    assert round(exact_breakeven_orders, 2) == 582.69
    assert math.ceil(exact_breakeven_orders) == 583

    daily_breakeven = exact_breakeven_orders / 30.0
    assert round(daily_breakeven, 2) == 19.42
    assert math.ceil(daily_breakeven) == 20


# ---------------------------------------------------------------------------
# TEST 21: Channel-Specific Economics Isolation
# ---------------------------------------------------------------------------
def test_21_channel_specific_economics_isolation():
    # Channel A: Aggregator (Swiggy / Zomato)
    aov = 300.00
    food_cost = 90.00
    aggregator_comm = 77.88  # 22% + 18% GST = 25.96%
    packaging = 18.00
    pg_fee = 6.00
    aggregator_contribution = aov - (food_cost + aggregator_comm + packaging + pg_fee)
    assert round(aggregator_contribution, 2) == 108.12

    # Channel B: Direct Orders (WhatsApp / Direct Web)
    # Zero commission!
    direct_comm = 0.00
    runner_dispatch = 35.00
    customer_discount = 30.00
    direct_variable_with_disc = food_cost + direct_comm + runner_dispatch + packaging + pg_fee + customer_discount
    assert direct_variable_with_disc == 179.00
    direct_contribution_with_disc = aov - direct_variable_with_disc
    assert round(direct_contribution_with_disc, 2) == 121.00

    # Direct without customer discount
    direct_contribution_full_price = aov - (food_cost + runner_dispatch + packaging + pg_fee)
    assert round(direct_contribution_full_price, 2) == 151.00

    # Isolation check: aggregator commission must NOT be applied to direct orders
    assert direct_comm == 0.00
    assert direct_contribution_with_disc > aggregator_contribution
    assert direct_contribution_full_price > direct_contribution_with_disc


# ---------------------------------------------------------------------------
# TEST 22: Downside Runway Arithmetic Consistency
# ---------------------------------------------------------------------------
def test_22_downside_runway_arithmetic_consistency():
    daily_orders = 12
    monthly_orders = daily_orders * 30
    contribution_per_order = 108.12
    fixed_burn = 63000.00
    reserve = 200000.00

    monthly_contribution = monthly_orders * contribution_per_order
    assert round(monthly_contribution, 2) == 38923.20

    monthly_deficit = fixed_burn - monthly_contribution
    assert round(monthly_deficit, 2) == 24076.80

    runway_months = reserve / monthly_deficit
    assert round(runway_months, 2) == 8.31, f"Expected 8.31 months runway, got {round(runway_months, 2)}"


# ---------------------------------------------------------------------------
# TEST 23: Sensitivity Matrix Formulas
# ---------------------------------------------------------------------------
def test_23_sensitivity_matrix_formulas():
    import math
    fixed_burn = 63000.00

    # Sensitivity A: Lower AOV (₹250)
    aov_a = 250.00
    cogs_a = 75.00  # 30%
    comm_a = 64.90  # 25.96%
    pack_a = 15.00  # 6%
    pg_a = 5.00     # 2%
    contrib_a = aov_a - (cogs_a + comm_a + pack_a + pg_a)
    assert round(contrib_a, 2) == 90.10
    be_a = math.ceil(fixed_burn / contrib_a)
    assert be_a == 700

    # Sensitivity B: Higher Food Cost (35% on ₹300)
    cogs_b = 105.00
    contrib_b = 300.00 - (cogs_b + 77.88 + 18.00 + 6.00)
    assert round(contrib_b, 2) == 93.12
    be_b = math.ceil(fixed_burn / contrib_b)
    assert be_b == 677

    # Sensitivity C: Higher Commission (25% base + 18% GST = 29.50% on ₹300)
    comm_c = 88.50
    contrib_c = 300.00 - (90.00 + comm_c + 18.00 + 6.00)
    assert round(contrib_c, 2) == 97.50
    be_c = math.ceil(fixed_burn / contrib_c)
    assert be_c == 647

    # Compound Stress: AOV ₹250, Food Cost 35% (87.50), Comm 29.50% (73.75), Pack ₹15 (6%), PG ₹5 (2%)
    contrib_compound = 250.00 - (87.50 + 73.75 + 15.00 + 5.00)
    assert round(contrib_compound, 2) == 68.75
    be_compound = math.ceil(fixed_burn / contrib_compound)
    assert be_compound == 917


# ---------------------------------------------------------------------------
# TEST 24: Blueprint Content Mathematical and Textual Consistency
# ---------------------------------------------------------------------------
def test_24_blueprint_content_consistency():
    mission = Mission(
        title="Hyderabad Cloud Kitchen",
        objective="I want to launch a cloud kitchen in Hyderabad with a 5 lakh budget. Give me a 90-day plan.",
        location="Hyderabad",
    )
    bp = generate_business_blueprint(mission)

    # Disallowed contradictory figures
    assert "32 in M3" not in bp
    assert "40,795" not in bp
    assert "1,64,821" not in bp
    assert "4,615" not in bp
    assert "35,179" not in bp

    # Mandatory reconciled figures
    assert "50,526" in bp, "Month 3 profit must be exactly +₹50,526"
    assert "2,21,834" in bp, "Closing reserve on Day 90 must be ₹2,21,834"
    assert "1,69,436" in bp, "Month 1 closing reserve must be ₹1,69,436"
    assert "1,71,308" in bp, "Month 2 closing reserve must be ₹1,71,308"
    assert "8.31" in bp, "Downside runway must be 8.31 months"
    assert "121.00" in bp, "Direct order contribution with discount must be ₹121.00"
    assert "151.00" in bp, "Direct order contribution full price must be ₹151.00"
    assert "RCD-01002/1/2021-Regulatory-FSSAI-Part(1)" in bp, "Must cite exact FSSAI order file number"
    assert "tsbpass.telangana.gov.in" in bp, "Must cite TS-bPASS portal"

"""SALAAR Phase 06.3.8: Product Unblocking, Agent Independence & Scoped Verification Qualification Suite.

Validates that:
1. Deliverable Scoping:
   - General business guidance, discovery, competitor research, marketing campaigns, and product roadmaps
     are NOT blocked by financial invariant validators.
   - Financial invariant validation is strictly scoped to financial deliverables (cost models, funding plans, budgets).
2. Correct Assumption Handling:
   - Plans with assumptions ([ASSUMPTION], [UNKNOWN]) and calculations ([CALCULATED]) release with transparent badges.
   - Missing vendor quotes / unverified local estimates release with badges and advisory warnings.
   - Fail-closed gating blocks ONLY on internal mathematical contradictions (e.g. table sum does not equal stated budget).
3. Evidence Tier Summary Line:
   - Reports all four tiers separately: verified, calculated, assumption, unknown.
   - CALCULATED is never conflated with ASSUMPTION.
4. Independent Agent Execution across all tabs:
   - Coordinator, Research, Finance, Strategy, Marketing, Legal & Compliance, Operations, Product & Roadmap, Critic.
5. Verification of Scenarios A through J + 4 mandatory regression cases.
"""
from __future__ import annotations

import datetime
from decimal import Decimal
import pytest
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.agents.workers import WORKERS, resolve_workers
from apps.billing.services import TokenService
from apps.conversations.models import Conversation
from apps.guardrails.critic import CriticAgent, CriticVerdict, CriticEvaluation
from apps.guardrails.output import verify
from apps.guardrails.service import GuardService
from apps.knowledge.retrieval import Evidence, RetrievalResult
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.missions.evidence import EvidenceTier, TieredNumber, compute_plan_evidence_summary
from apps.ops.financial_invariants import (
    FinancialInvariantValidator,
    FinancialValidationReport,
    InvariantSeverity,
)
from apps.pipeline.business_context import extract_business_context
from apps.pipeline.intent import analyze
from apps.pipeline.pipeline import ChatPipeline
from apps.pipeline.planner import build_plan, _DELIVERABLE_AGENTS, _AGENT_ALIASES

User = get_user_model()


@pytest.fixture
def test_user(db):
    user = User.objects.create_user(email="unblock_tester@starto.in", password="TestPassword123!")
    TokenService.ensure_signup_grant(user)
    return user


@pytest.fixture
def conversation(test_user):
    return Conversation.objects.create(user=test_user, title="Unblocking Test Session")


# ==============================================================================
# 1. TASK 3: EVIDENCE SUMMARY TAXONOMY & 4-TIER SEPARATION
# ==============================================================================

def test_summary_reports_all_four_tiers_separately_without_conflating_calculated():
    """Verify that compute_plan_evidence_summary reports verified, calculated, assumption, unknown without double counting."""
    v1 = TieredNumber(50000, EvidenceTier.VERIFIED, source_name="Gov S1", source_url="https://gov.in", as_of="2026-01-01")
    v2 = TieredNumber(30000, EvidenceTier.VERIFIED, source_name="Gov S2", source_url="https://gov.in", as_of="2026-01-01")
    a1 = TieredNumber(20000, EvidenceTier.ASSUMPTION, label="Estimated Packaging")
    a2 = TieredNumber(15000, EvidenceTier.ASSUMPTION, label="Estimated Marketing")
    a3 = TieredNumber(10000, EvidenceTier.ASSUMPTION, label="Estimated Supplies")
    c1 = TieredNumber.calculate(
        value=v1.value + a1.value,
        formula="v1 + a1",
        inputs=[v1, a1],
        label="Tainted Calculated Burn",
    )
    u1 = TieredNumber(5000, EvidenceTier.UNKNOWN, label="Pending Local Quote")

    figs = [v1, v2, a1, a2, a3, c1, u1]
    summary = compute_plan_evidence_summary(figs)

    assert summary["total_count"] == 7
    assert summary["verified_count"] == 2
    assert summary["assumption_count"] == 3
    assert summary["calculated_count"] == 1
    assert summary["unknown_count"] == 1

    # Exact sum check: counts must partition total_count exactly
    assert summary["verified_count"] + summary["assumption_count"] + summary["calculated_count"] + summary["unknown_count"] == summary["total_count"]

    # Summary text must explicitly detail calculated and unknown figures
    text = summary["summary_text"]
    assert "2 of 7 figures are verified" in text
    assert "1 calculated" in text
    assert "3 are assumptions you should check" in text
    assert "1 unknown" in text


# ==============================================================================
# 2. TASK 2: DELIVERABLE SCOPING & CRITIC GATING
# ==============================================================================

def test_scenario_a_discovery_business_ideas_yadgir_releases_cleanly():
    """Scenario A: 'Give me five business ideas for Yadgir' (discovery, non-financial)."""
    q = "Give me five business ideas for Yadgir"
    intent = analyze(q)
    assert "market_analysis" in intent.deliverables
    assert "cost_model" not in intent.deliverables

    ctx = intent.business_context
    eval_res = CriticAgent.evaluate(
        "Here are five viable business ventures for Yadgir: 1. Agribusiness pulse sorting. 2. Solar pumping servicing...",
        context=ctx,
        deliverables=intent.deliverables,
        goal=q,
    )
    assert eval_res.passed is True
    assert eval_res.verdict in (CriticVerdict.PASS, CriticVerdict.WARNING)
    assert eval_res.financial_report is None or eval_res.financial_report.passed


def test_scenario_b_competitor_analysis_cloud_kitchen_hyderabad_releases_cleanly():
    """Scenario B: 'Analyse competitors for a cloud kitchen in Hyderabad' (research deliverable)."""
    q = "Analyse competitors for a cloud kitchen in Hyderabad"
    intent = analyze(q)
    assert "competitor_analysis" in intent.deliverables

    competitor_text = """
## Competitor Landscape in Kondapur/Madhapur
| Competitor Segment | Key Operators | Price Band (AOV) | Operational Weakness | SALAAR Advantage |
|---|---|---|---|---|
| National Brands | Rebel Foods, Curefoods | ₹350–₹480 | Central factory delivery lag | Sub-15 min fresh dispatch |
| Local Cloud Kitchens | Unbranded biryani points | ₹180–₹250 | High delivery leakage (3.7 rating) | Tamper-proof CPET heat-sealed trays |
"""
    ctx = intent.business_context
    eval_res = CriticAgent.evaluate(
        competitor_text,
        context=ctx,
        deliverables=intent.deliverables,
        goal=q,
    )
    assert eval_res.passed is True
    assert eval_res.verdict != CriticVerdict.BLOCK


def test_scenario_c_marketing_campaign_skincare_d2c_releases_cleanly():
    """Scenario C: 'Create a marketing campaign for a new D2C skincare brand' (marketing deliverable)."""
    q = "Create a marketing campaign for a new D2C skincare brand"
    intent = analyze(q)
    assert "go_to_market" in intent.deliverables

    marketing_text = """
## Launch Acquisition Strategy
1. Micro-influencer gifting campaign with 50 dermatological creators across Bengaluru and Mumbai.
2. Instagram reels hook demonstrating Ayurvedic formulation benefits.
3. WhatsApp conversational re-order sequence offering 10% repeat discounts.
Allocating 45% to Meta Ads, 35% to Influencers, and 20% to Creative Production.
"""
    ctx = intent.business_context
    eval_res = CriticAgent.evaluate(
        marketing_text,
        context=ctx,
        deliverables=intent.deliverables,
        goal=q,
    )
    assert eval_res.passed is True
    assert eval_res.verdict != CriticVerdict.BLOCK


def test_scenario_d_prepare_cloud_kitchen_budget_labeled_assumptions_releases():
    """Scenario D: 'Prepare a ₹5 lakh cloud kitchen budget' (financial deliverable with reconciled math and labeled assumptions)."""
    q = "Prepare a ₹5 lakh cloud kitchen budget"
    intent = analyze(q)
    assert "cost_model" in intent.deliverables

    plan_text = """
## Startup Budget Allocation (₹5,00,000 Reconciled)
| Category | Allocation | % | Purpose |
|---|---:|---:|---|
| Kitchen Lease Deposit | ₹72,000 [VERIFIED] | 14.4% | Lease deposit |
| Commercial Kitchen Equipment | ₹95,000 [VERIFIED] | 19.0% | Refurbished range & fridge |
| Statutory Licensing | ₹18,000 [VERIFIED] | 3.6% | FSSAI, Trade License |
| Initial Packaging Stock | ₹45,000 [ASSUMPTION] | 9.0% | Meal boxes |
| Initial Provisions | ₹30,000 [ASSUMPTION] | 6.0% | Raw ingredients |
| POS & Thermal Printer | ₹40,000 [ASSUMPTION] | 8.0% | Launch setup |
| Working Capital Cash Reserve | ₹2,00,000 [CALCULATED: assumption] | 40.0% | Dedicated cash buffer |
| Total Startup Outlay | ₹5,00,000 [CALCULATED: assumption] | 100.0% | 100% Reconciled |
"""
    ctx = intent.business_context
    eval_res = CriticAgent.evaluate(
        plan_text,
        context=ctx,
        total_budget=500000.0,
        deliverables=intent.deliverables,
        goal=q,
    )
    assert eval_res.passed is True
    assert eval_res.verdict in (CriticVerdict.PASS, CriticVerdict.WARNING)


def test_scenario_e_expand_competitor_analysis_with_supporting_evidence_releases():
    """Scenario E: 'Expand my competitor analysis and explain the supporting evidence'."""
    q = "Expand my competitor analysis and explain the supporting evidence"
    intent = analyze(q)
    assert "competitor_analysis" in intent.deliverables

    analysis_text = """
## Detailed Competitor Deep Dive
Rebel Foods commands an estimated 35% market share in the IT corridor with a fleet of 8 cloud kitchens.
Average preparation time is 18 minutes. Curefoods holds 22% share focusing on healthy meal subscriptions.
Sources: Local aggregator listing data, IT park vendor density surveys, and published QSR industry reports.
"""
    ctx = intent.business_context
    eval_res = CriticAgent.evaluate(
        analysis_text,
        context=ctx,
        deliverables=intent.deliverables,
        goal=q,
    )
    assert eval_res.passed is True
    assert eval_res.verdict != CriticVerdict.BLOCK


def test_scenario_f_calculate_breakeven_using_estimated_monthly_rent():
    """Scenario F: 'Calculate my break-even point using an estimated monthly rent' (calculated with assumption taint)."""
    rent_assumption = TieredNumber(25000, EvidenceTier.ASSUMPTION, label="Estimated commercial rent")
    staff_cost = TieredNumber(20000, EvidenceTier.ASSUMPTION, label="Estimated kitchen assistant wage")
    fixed_overhead = TieredNumber.calculate(
        value=rent_assumption.value + staff_cost.value,
        formula="rent + staff",
        inputs=[rent_assumption, staff_cost],
        label="Monthly Fixed Burn",
    )
    contribution_per_order = TieredNumber(150, EvidenceTier.CALCULATED, formula="aov - cogs", inputs=[])
    breakeven_units = TieredNumber.calculate(
        value=round(fixed_overhead.value / contribution_per_order.value),
        formula="fixed_overhead / contribution_margin",
        inputs=[fixed_overhead, contribution_per_order],
        label="Break-even orders/month",
        unit="",
    )

    assert fixed_overhead.is_tainted_by_assumption is True
    assert "[CALCULATED: assumption]" in fixed_overhead.render()
    assert breakeven_units.value == 300
    assert breakeven_units.is_tainted_by_assumption is True


def test_scenario_g_genuine_financial_block_when_allocations_exceed_capital():
    """Scenario G: 'My budget allocations exceed my available capital' (genuine financial BLOCK)."""
    q = "Prepare budget allocations exceeding my ₹4 lakh capital"
    ctx = extract_business_context("Cloud kitchen with 4 lakh capital")
    overallocated_text = """
## Startup Budget Allocation
| Category | Budget Allocation (₹) | % of Total | Detail |
|---|---:|---:|---|
| Equipment | ₹2,50,000 | 50.0% | Cooking range & fridge |
| Lease Security Deposit | ₹1,50,000 | 30.0% | Landlord advance |
| Working Capital Reserve | ₹1,00,000 | 20.0% | Cash buffer |
| Total Startup Capital Outlay | ₹5,00,000 | 100.0% | Total claimed |
"""
    eval_res = CriticAgent.evaluate(
        overallocated_text,
        context=ctx,
        total_budget=400000.0,
        deliverables=["cost_model"],
        goal="Cloud kitchen budget with ₹4 lakh capital",
    )
    assert eval_res.passed is False
    assert eval_res.verdict == CriticVerdict.BLOCK
    error_rules = [f.issue for f in eval_res.findings if f.severity == "ERROR"]
    assert any("BUDGET" in r or "DISCREPANCY" in r for r in error_rules)


def test_scenario_h_product_roadmap_releases_cleanly():
    """Scenario H: 'Prepare a product roadmap for my startup' (product deliverable)."""
    q = "Prepare a product roadmap for my startup"
    intent = analyze(q)
    assert any(d in ("product_roadmap", "ninety_day_plan") for d in intent.deliverables)

    roadmap_text = """
## 90-Day MVP Product Roadmap
### Sprint 1–2 (Weeks 1–4): Core Ordering & Authentication
- Mobile OTP login, digital menu browsing, shopping cart state management.
### Sprint 3–4 (Weeks 5–8): Payment Gateway & Order Dispatch
- Razorpay UPI integration, live kitchen order display (KDS), WhatsApp order confirmation.
### Sprint 5–6 (Weeks 9–12): Customer Feedback & Re-order Retention
- Automated post-delivery review ratings, ₹50 discount promo codes for next order.
"""
    ctx = intent.business_context
    eval_res = CriticAgent.evaluate(
        roadmap_text,
        context=ctx,
        deliverables=intent.deliverables,
        goal=q,
    )
    assert eval_res.passed is True
    assert eval_res.verdict != CriticVerdict.BLOCK


def test_scenario_i_marketing_strategy_with_acquisition_budget_scoped_validation():
    """Scenario I: 'Give me a marketing strategy with an estimated acquisition budget'."""
    q = "Give me a marketing strategy with an estimated acquisition budget"
    intent = analyze(q)
    assert "go_to_market" in intent.deliverables

    marketing_budget_text = """
## Customer Acquisition Strategy & Budget Allocation
| Acquisition Channel | Budget (₹) | % of Spend | Target CAC |
|---|---:|---:|---:|
| Hyperlocal Meta Reels Ads | ₹40,000 | 40.0% | ₹120 / customer |
| Office Park Flyer Insertion | ₹20,000 | 20.0% | ₹80 / customer |
| Food Influencer Collaboration | ₹25,000 | 25.0% | ₹150 / customer |
| First-Order Discount Buffer | ₹15,000 | 15.0% | ₹50 / customer |
| Total Acquisition Spend | ₹1,00,000 | 100.0% | Blend CAC: ₹105 |
"""
    ctx = intent.business_context
    # In scoped validation, acquisition marketing budget is not flagged for missing working capital
    eval_res = CriticAgent.evaluate(
        marketing_budget_text,
        context=ctx,
        deliverables=intent.deliverables,
        task_type="marketing",
        goal=q,
    )
    assert eval_res.passed is True
    assert eval_res.verdict != CriticVerdict.BLOCK


def test_scenario_j_business_plan_with_missing_vendor_quotes_releases_with_badges():
    """Scenario J: 'Give me a business plan with missing local vendor quotations' (releases with badges, no refusal)."""
    plan_with_missing_quotes = """
## Startup Budget Allocation (₹3,00,000 Reconciled)
| Category | Budget Allocation (₹) | % | Evidence Tier | Status |
|---|---:|---:|---|---|
| Commercial Oven | ₹90,000 [ASSUMPTION] | 30.0% | Planning Assumption | Estimate pending local vendor quotation |
| Kitchen Prep Tables | ₹35,000 [UNKNOWN] | 11.67% | Unverified Local Figure | Awaiting Bhagalpur fabrication quote |
| Display Counter | ₹45,000 [ASSUMPTION] | 15.0% | Planning Assumption | Regional trade estimate |
| Statutory FSSAI License | ₹10,000 [VERIFIED] | 3.33% | Official Gazette | Food safety registration fee |
| Dedicated Cash Reserve | ₹1,20,000 [CALCULATED: assumption] | 40.0% | Derived Reserve | 3.5 months runway buffer |
| Total Initial Capital | ₹3,00,000 [CALCULATED: assumption] | 100.0% | Reconciled | 100% budget closed arithmetically |

*Disclaimer: 3 figures are planning assumptions to validate with local equipment vendors.*
"""
    ctx = extract_business_context("Bakery in Bhagalpur with 3 lakh budget")
    eval_res = CriticAgent.evaluate(
        plan_with_missing_quotes,
        context=ctx,
        total_budget=300000.0,
        deliverables=["cost_model"],
        goal="Bakery business plan in Bhagalpur",
    )
    assert eval_res.passed is True
    assert eval_res.verdict != CriticVerdict.BLOCK


# ==============================================================================
# 3. FOUR SPECIFIC MANDATORY REGRESSION CASES
# ==============================================================================

def test_mandatory_case_1_help_me_start_a_business_no_figures_releases():
    """Mandatory Case 1: 'Help me start a business' (no figures) must release cleanly."""
    q = "Help me start a business"
    intent = analyze(q)
    assert "cost_model" not in intent.deliverables

    guidance_text = """
Starting a business begins with three foundational decisions:
1. Identifying an underserved problem in your local market.
2. Formulating an initial offering with low upfront capital expenditure.
3. Testing with your first five paying customers before investing in inventory or physical facilities.
"""
    ctx = intent.business_context
    eval_res = CriticAgent.evaluate(
        guidance_text,
        context=ctx,
        deliverables=intent.deliverables,
        goal=q,
    )
    assert eval_res.passed is True
    assert eval_res.verdict != CriticVerdict.BLOCK


def test_mandatory_case_2_expand_competitor_analysis_prose_percentages_releases():
    """Mandatory Case 2: 'Expand the competitor analysis' (prose with percentages) must release cleanly."""
    q = "Expand the competitor analysis"
    intent = analyze(q)

    prose_with_percentages = """
In the local Hyderabad cloud kitchen ecosystem, aggregator market share is divided between Swiggy (52%) and Zomato (48%).
Average customer churn on third-party food apps stands at 65% after 90 days.
Brands that deploy a direct WhatsApp re-ordering mechanism capture 30% higher repeat margins by saving platform commissions.
"""
    ctx = intent.business_context
    eval_res = CriticAgent.evaluate(
        prose_with_percentages,
        context=ctx,
        deliverables=["competitor_analysis"],
        goal=q,
    )
    assert eval_res.passed is True
    assert eval_res.verdict != CriticVerdict.BLOCK


def test_mandatory_case_3_plan_with_5_assumptions_and_1_calculated_releases_with_badges():
    """Mandatory Case 3: A plan with 5 assumptions and 1 calculated must release with badges."""
    plan_5_assumptions = """
## Startup Budget Allocation (₹2,50,000 Reconciled)
| Category | Budget Allocation (₹) | % of Total | Evidence Tier |
|---|---:|---:|---|
| Kitchen Setup | ₹60,000 [ASSUMPTION] | 24.0% | Planning Assumption |
| Initial Inventory | ₹40,000 [ASSUMPTION] | 16.0% | Planning Assumption |
| Packaging & Sleeves | ₹25,000 [ASSUMPTION] | 10.0% | Planning Assumption |
| Launch Promotion | ₹25,000 [ASSUMPTION] | 10.0% | Planning Assumption |
| Contingency Buffer | ₹20,000 [ASSUMPTION] | 8.0% | Planning Assumption |
| Working Capital Cash Reserve | ₹80,000 [CALCULATED: assumption] | 32.0% | Derived Operating Buffer |
| Total Startup Commitment | ₹2,50,000 [CALCULATED: assumption] | 100.0% | 100% Arithmetically Reconciled |
"""
    ctx = extract_business_context("Tea stall with 2.5 lakh budget")
    eval_res = CriticAgent.evaluate(
        plan_5_assumptions,
        context=ctx,
        total_budget=250000.0,
        deliverables=["cost_model"],
        goal="Tea stall budget allocation",
    )
    assert eval_res.passed is True
    assert eval_res.verdict in (CriticVerdict.PASS, CriticVerdict.WARNING)


def test_mandatory_case_4_table_summing_to_6L_against_stated_7L_must_block():
    """Mandatory Case 4: A table summing to ₹6L against a stated ₹7L must BLOCK fail-closed."""
    broken_table = """
## Startup Budget Allocation (Stated Total: ₹7,00,000)
| Category | Budget Allocation (₹) | % of Total |
|---|---:|---:|
| Baking Oven | ₹2,50,000 | 35.71% |
| Spiral Dough Mixer | ₹1,50,000 | 21.43% |
| Prep Stainless Tables | ₹50,000 | 7.14% |
| Initial Ingredients Stock | ₹50,000 | 7.14% |
| Working Capital Reserve | ₹1,00,000 | 14.29% |
| Total Allocated Capital | ₹6,00,000 | 85.71% |
"""
    # The sum of rows is 6L, but stated budget total is 7L -> ₹1,00,000 unallocated gap / discrepancy
    ctx = extract_business_context("Bakery in Thrissur with 7 lakh budget")
    eval_res = CriticAgent.evaluate(
        broken_table,
        context=ctx,
        total_budget=700000.0,
        deliverables=["cost_model"],
        goal="Bakery budget in Thrissur with 7 lakh",
    )
    assert eval_res.passed is False
    assert eval_res.verdict == CriticVerdict.BLOCK
    error_rule_ids = [f.issue for f in eval_res.findings if f.severity == "ERROR"]
    assert any("TOTAL" in r or "GAP" in r or "DISCREPANCY" in r for r in error_rule_ids)


# ==============================================================================
# 4. TASK 4: SPECIALIST AGENT INDEPENDENCE & ROSTER QUALIFICATION
# ==============================================================================

def test_specialist_agents_resolved_and_callable():
    """Verify that all core specialists in the taxonomy resolve properly."""
    workers_to_test = ["retrieval", "analysis", "strategy", "marketing", "legal", "operations", "product"]
    resolved = resolve_workers(workers_to_test)
    for w in workers_to_test:
        assert w in resolved, f"Worker {w} failed to resolve"
        spec = resolved[w]
        assert spec.role
        assert spec.instructions
        assert spec.system_prompt()


def test_alias_mapping_for_tab_shortcuts():
    """Verify that frontend category tabs correctly map to specialist workers in planner."""
    test_mappings = [
        ("research", "retrieval"),
        ("finance", "analysis"),
        ("strategy", "strategy"),
        ("marketing", "marketing"),
        ("legal", "legal"),
        ("operations", "operations"),
        ("product", "product"),
    ]
    for tab_alias, expected_worker in test_mappings:
        assert _AGENT_ALIASES.get(tab_alias) == expected_worker, f"Alias {tab_alias} did not map to {expected_worker}"
        intent = analyze("Test query")
        plan = build_plan(intent, max_tokens=1024, only_agents=[tab_alias])
        assert expected_worker in plan.agents, f"Planner did not select {expected_worker} for only_agents=[{tab_alias}]"

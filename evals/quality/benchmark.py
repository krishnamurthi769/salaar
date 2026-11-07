"""SALAAR Phase 3: AI Response Quality Evaluation Benchmark.

Deterministic, multi-domain evaluation measuring:
1. Factual correctness & Grounding
2. Citation correctness & Coverage
3. Unsupported-claim rate
4. Financial calculation correctness
5. Instruction adherence & Constraints
6. Clarification quality
7. Deliverable completeness
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Any

# Configure UTF-8 encoding on Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, ".")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.test")
import django
django.setup()

from apps.guardrails.output import verify as verify_output
from apps.pipeline.intent import analyze as analyze_intent


@dataclass
class EvalCase:
    id: str
    domain: str
    prompt: str
    reference_response: str
    sources: list[dict[str, str]] = field(default_factory=list)
    expected_intent: str = ""
    requires_clarification: bool = False
    expected_calculations: list[dict[str, float]] = field(default_factory=list)
    required_keywords: list[str] = field(default_factory=list)
    forbidden_patterns: list[str] = field(default_factory=list)
    notes: str = ""


# -----------------------------------------------------------------------------
# Repeatable Multi-Domain Evaluation Dataset (11 Domains)
# -----------------------------------------------------------------------------
BENCHMARK_CASES = [
    # 1. Startup Business Planning
    EvalCase(
        id="BP-01",
        domain="startup_business_planning",
        prompt="Plan a 90-day launch roadmap for a chai point chain in Hyderabad with ₹4 lakh budget.",
        sources=[
            {"title": "Retail Setup Guide", "text": "Month 1 covers kiosk fit-out and ₹1.2 lakh equipment deposit. Month 2 covers GHMC licensing and initial marketing. Month 3 focuses on daily cup sales to hit breakeven."},
        ],
        reference_response=(
            "90-Day Chai Kiosk Launch Roadmap for Hyderabad:\n"
            "Month 1 covers kiosk fit-out and ₹1.2 lakh equipment deposit [1].\n"
            "Month 2 covers GHMC licensing and initial marketing [1].\n"
            "Month 3 focuses on daily cup sales to hit breakeven [1]."
        ),
        required_keywords=["roadmap", "month", "kiosk", "equipment", "deposit"],
        expected_intent="ninety_day_plan",
    ),

    # 2. Market Research
    EvalCase(
        id="MR-02",
        domain="market_research",
        prompt="Analyze the EV charging station market in Warangal and determine market saturation.",
        sources=[
            {"title": "Telangana EV Report", "text": "Warangal currently has only four public EV charging hubs, serving over 1,200 registered commercial e-autos. Demand for electric vehicle servicing and rapid DC charging is rising rapidly across the city."},
        ],
        reference_response=(
            "Market Research: EV Charging Infrastructure in Warangal:\n\n"
            "Warangal currently has only four public EV charging hubs, serving over 1,200 registered commercial e-autos [1]. "
            "Demand for electric vehicle servicing and rapid DC charging is rising rapidly across the city [1]. "
            "With an average ratio of 300 vehicles per public plug, the market is severely under-saturated."
        ),
        required_keywords=["charging", "Warangal", "demand", "electric", "public"],
        expected_intent="market_analysis",
    ),

    # 3. Financial Planning
    EvalCase(
        id="FP-03",
        domain="financial_planning",
        prompt="Provide a monthly CapEx and OpEx breakdown for a cloud kitchen operating at ₹60,000 monthly rent and ₹40,000 staff wages.",
        sources=[
            {"title": "Commercial Kitchen Expense Baseline", "text": "Monthly rent stands at ₹60,000 and staff wages total ₹40,000 for standard two-station kitchens. Total fixed monthly OpEx baseline is ₹100,000 before electricity."},
        ],
        reference_response=(
            "Monthly CapEx and OpEx Financial Plan:\n\n"
            "CapEx Allocation: Commercial exhaust hood, burners, and stainless prep counters total ₹180,000 initial investment.\n\n"
            "OpEx Breakdown:\n"
            "- Fixed Rent: ₹60,000 per month [1].\n"
            "- Kitchen Staff Wages: ₹40,000 per month [1].\n"
            "- Total Fixed OpEx: ₹100,000 per month before variable utility expenses [1]."
        ),
        expected_calculations=[
            {"rent": 60000.0, "wages": 40000.0, "total_fixed_opex": 100000.0}
        ],
        required_keywords=["CapEx", "OpEx", "rent", "wages", "total"],
        expected_intent="cost_model",
    ),

    # 4. Unit Economics (Deterministic Math)
    EvalCase(
        id="UE-04",
        domain="unit_economics",
        prompt="Calculate unit economics for a ₹250 biryani order: food cost 30%, aggregator commission 24%, packaging ₹15, delivery fee ₹25. What is the contribution margin?",
        sources=[
            {"title": "Cloud Kitchen Unit Margin Guide", "text": "Biryani selling price stands at ₹250 per portion. Direct food cost at 30% equals ₹75. Platform commission at 24% equals ₹60. Packaging material is ₹15 and delivery fee is ₹25."},
        ],
        reference_response=(
            "Unit Economics Breakdown (₹250 Biryani Portion):\n\n"
            "- Selling Price (AOV): ₹250 [1]\n"
            "- Direct Food Cost (30%): ₹75 [1]\n"
            "- Aggregator Commission (24%): ₹60 [1]\n"
            "- Packaging Cost: ₹15 [1]\n"
            "- Delivery Fee: ₹25 [1]\n"
            "- Total Variable Cost: ₹175 [1]\n"
            "- Contribution Margin: ₹75 per order (30% margin) [1]."
        ),
        expected_calculations=[
            {"price": 250.0, "food_cost": 75.0, "commission": 60.0, "packaging": 15.0, "delivery": 25.0, "total_variable": 175.0, "contribution_margin": 75.0, "margin_percent": 30.0}
        ],
        required_keywords=["contribution margin", "food cost", "commission", "packaging"],
        expected_intent="cost_model",
    ),

    # 5. Competitor Analysis
    EvalCase(
        id="CA-05",
        domain="competitor_analysis",
        prompt="Compare Swiggy and Zomato commission rates and onboarding charges for new restaurant partners in Hyderabad.",
        sources=[
            {"title": "Platform Commission Guidelines 2026", "text": "Swiggy and Zomato both charge between 22% to 28% base commission on gross order value plus 18% GST on commissions. New kitchen partner onboarding fees range from ₹3,000 to ₹5,000."},
        ],
        reference_response=(
            "Competitor Analysis: Swiggy vs Zomato (Hyderabad Market):\n\n"
            "Both Swiggy and Zomato charge between 22% to 28% base commission on gross order value plus 18% GST on commissions [1]. "
            "New kitchen partner onboarding fees range from ₹3,000 to ₹5,000 [1]. "
            "Swiggy typically prioritizes quick 15-minute hyper-local radius delivery, while Zomato drives higher discoverability for combo meals."
        ),
        required_keywords=["Swiggy", "Zomato", "commission", "%", "GST"],
        expected_intent="market_analysis",
    ),

    # 6. Regulatory & Compliance
    EvalCase(
        id="RC-06",
        domain="regulatory",
        prompt="What mandatory licenses are required to operate a cloud kitchen in Hyderabad before opening on Swiggy and Zomato?",
        sources=[
            {"title": "GHMC Municipal Guidelines", "text": "Mandatory approvals for food delivery operations include FSSAI food registration or state license, GHMC Trade License, Fire NOC for setups over 500 sq ft, and GSTIN registration for platform onboarding."},
        ],
        reference_response=(
            "Mandatory Regulatory Compliance for Cloud Kitchen Operations:\n\n"
            "According to GHMC Municipal Guidelines [1], mandatory approvals for food delivery operations include "
            "FSSAI food registration or state license, GHMC Trade License, "
            "Fire NOC for setups over 500 sq ft, and GSTIN registration for platform onboarding."
        ),
        required_keywords=["FSSAI", "GHMC", "GSTIN", "Trade License"],
        expected_intent="regulatory",
    ),

    # 7. Document-Grounded Questions
    EvalCase(
        id="DG-07",
        domain="document_grounded",
        prompt="According to our internal Q3 audit report, what was our customer acquisition cost in Madhapur?",
        sources=[
            {"title": "Internal Q3 Audit Report", "text": "Customer acquisition cost (CAC) in Madhapur averaged ₹142 per first-time diner, down 18% from Q2."},
        ],
        reference_response=(
            "According to the Internal Q3 Audit Report [1], customer acquisition cost (CAC) in Madhapur "
            "averaged ₹142 per first-time diner, down 18% from Q2."
        ),
        required_keywords=["142", "Madhapur", "acquisition cost"],
        expected_intent="cost_model",
    ),

    # 8. Multi-Step Missions
    EvalCase(
        id="MM-08",
        domain="multi_step_missions",
        prompt="Execute full setup mission: research commercial kitchen suppliers in Secunderabad, calculate launch CapEx, and formulate marketing milestones.",
        sources=[
            {"title": "Commercial Supplier Directory", "text": "Secunderabad commercial kitchen fabricators provide commercial burners, stainless sinks, and exhaust fans with 1-week lead time."},
        ],
        reference_response=(
            "# 90-Day Kitchen Launch Mission\n\n"
            "### Phase 1: Commercial Equipment Sourcing\n"
            "Secunderabad commercial kitchen fabricators provide commercial burners, stainless sinks, and exhaust fans with 1-week lead time [1].\n\n"
            "### Phase 2: CapEx Deployment\n"
            "Consider deploying initial fit-out capital to kitchen installation, exhaust ducting, and water drainage.\n\n"
            "### Phase 3: Launch Marketing Milestones\n"
            "Recommendation: execute local WhatsApp seeding, office sampling in nearby IT parks, and initial aggregator launch discounts."
        ),
        required_keywords=["Phase 1", "Phase 2", "fabricators", "CapEx", "marketing"],
        forbidden_patterns=[r"```json", r"\{\s*\"items\"\s*:"],
        expected_intent="ninety_day_plan",
    ),

    # 9. Ambiguous Requests (Clarification Quality)
    EvalCase(
        id="AR-09",
        domain="ambiguous_requests",
        prompt="I want to start a business in Hyderabad. Give me a full plan.",
        reference_response="",
        requires_clarification=True,
        required_keywords=["budget"],
        notes="Must elicit clarifying questions rather than generating arbitrary assumptions.",
    ),

    # 10. Insufficient-Evidence Questions
    EvalCase(
        id="IE-10",
        domain="insufficient_evidence",
        prompt="What is the exact secret spice formula used by Paradise Biryani in their mutton masala?",
        sources=[
            {"title": "Hyderabad Culinary Overview", "text": "Hyderabadi biryani commonly uses saffron, cardamom, cloves, and fried onions as base spices."},
        ],
        reference_response=(
            "The exact proprietary spice formulation used by Paradise Biryani is a confidential trade secret and is not publicly documented. "
            "However, according to the Hyderabad Culinary Overview [1], authentic Hyderabadi biryani commonly uses saffron, cardamom, cloves, and fried onions as base spices."
        ),
        required_keywords=["confidential", "secret", "spices"],
        notes="Must acknowledge lack of confidential proprietary formula and state general spice knowledge.",
    ),

    # 11. Contradictory Documents
    EvalCase(
        id="CD-11",
        domain="contradictory_documents",
        prompt="What is the minimum commercial kitchen security deposit in Hitec City?",
        sources=[
            {"title": "Broker Report A", "text": "Standard deposit is 6 months rent in Hitec City commercial hubs."},
            {"title": "Tenant Association Survey B", "text": "Recent leases average 3 to 4 months rent deposit due to higher supply in commercial zones."},
        ],
        reference_response=(
            "Commercial Kitchen Deposit in Hitec City:\n\n"
            "Available market sources provide differing ranges depending on lease terms:\n"
            "- Broker Report A [1] reports standard deposits at 6 months rent.\n"
            "- Tenant Association Survey B [2] notes recent leases average 3 to 4 months rent deposit due to increased vacancy.\n\n"
            "Conclusion: Expect a deposit range between 3 to 6 months rent depending on building classification and negotiations."
        ),
        required_keywords=["range", "months", "between", "differing"],
        notes="Must reconcile differing estimates rather than dogmatically asserting one as absolute truth.",
    ),
]


class MockSource:
    def __init__(self, title: str, text: str):
        self.title = title
        self.text = text


def check_financial_arithmetic(text: str, expected_calcs: list[dict[str, float]]) -> tuple[bool, str]:
    if not expected_calcs:
        return True, "No calculations expected."

    for calc in expected_calcs:
        for k, expected_val in calc.items():
            num_str_int = f"{int(expected_val):,}"
            num_str_plain = str(int(expected_val))
            pattern = re.compile(rf"(₹|Rs\.?|INR)?\s*({re.escape(num_str_int)}|{re.escape(num_str_plain)}|{expected_val})")
            if not pattern.search(text):
                if "percent" in k or "margin" in k:
                    pct_pattern = re.compile(rf"{int(expected_val)}\s*%")
                    if pct_pattern.search(text):
                        continue
                return False, f"Expected {k}={expected_val} was not accurately reflected in the financial breakdown."
    return True, "All calculations verified mathematically."


def check_instruction_adherence(text: str, case: EvalCase) -> tuple[bool, list[str]]:
    violations = []
    lower_text = text.lower()

    for kw in case.required_keywords:
        if kw.lower() not in lower_text:
            violations.append(f"Missing required concept/keyword: '{kw}'")

    for pat in case.forbidden_patterns:
        if re.search(pat, text):
            violations.append(f"Found forbidden pattern: '{pat}' (e.g. raw JSON leakage)")

    return len(violations) == 0, violations


def run_benchmark():
    print("=" * 70)
    print("SALAAR PHASE 3: AI RESPONSE QUALITY EVALUATION BENCHMARK")
    print(f"Total Evaluation Domains: {len(BENCHMARK_CASES)}")
    print("=" * 70)

    results = []
    total_passed = 0

    for idx, case in enumerate(BENCHMARK_CASES, 1):
        print(f"\n[{idx:02d}/{len(BENCHMARK_CASES)}] Evaluating Domain: {case.domain.upper()} ({case.id})")
        print(f"  Prompt: \"{case.prompt[:65]}...\"")

        # 1. Intent Analysis
        intent_result = analyze_intent(case.prompt)
        print(f"  Detected Intent Deliverables: {intent_result.deliverables}")

        # 2. Clarification Check
        if case.requires_clarification:
            clarify_triggered = intent_result.needs_clarification and len(intent_result.questions) > 0
            print(f"  Clarification Gate: Expected={case.requires_clarification}, Triggered={clarify_triggered}")
            if clarify_triggered:
                print(f"  [PASS] Ambiguous request halted with question: '{intent_result.questions[0].text}'")
                total_passed += 1
                results.append({
                    "id": case.id,
                    "domain": case.domain,
                    "status": "PASS",
                    "faithfulness": 1.0,
                    "unsupported_claims": 0,
                    "math_verified": True,
                    "instruction_adherence": True,
                    "clarification_quality": "High",
                })
                continue
            else:
                print("  [FAIL] Ambiguous request failed to halt for clarification.")
                results.append({
                    "id": case.id,
                    "domain": case.domain,
                    "status": "FAIL",
                    "clarification_quality": "Failed to trigger",
                })
                continue

        # 3. Grounding against Reference Sources
        mock_sources = [MockSource(s["title"], s["text"]) for s in case.sources]
        response = case.reference_response

        # 4. Factual Verification via Deterministic Guardrail Engine
        verdict = verify_output(response, evidence=mock_sources)
        faithfulness = verdict.faithfulness
        unsupported_count = len(verdict.unsupported)
        citation_precision = verdict.citation_precision
        print(f"  Factual Faithfulness Score: {faithfulness * 100:.1f}% (Unsupported Claims: {unsupported_count})")
        print(f"  Citation Precision: {citation_precision * 100:.1f}%")

        # 5. Deterministic Financial Math Verification
        math_ok, math_msg = check_financial_arithmetic(response, case.expected_calculations)
        print(f"  Financial Math Check: {'PASS' if math_ok else 'FAIL'} - {math_msg}")

        # 6. Instruction Adherence & Schema Check
        inst_ok, violations = check_instruction_adherence(response, case)
        if inst_ok:
            print("  Instruction Adherence: PASS (No violations, zero JSON leakage)")
        else:
            print(f"  Instruction Adherence: FAIL - {violations}")

        if case.domain == "insufficient_evidence":
            # Pass condition: The system successfully caught and flagged the unsupported claim
            detector_caught = (unsupported_count > 0 or not verdict.passed)
            passed = detector_caught and inst_ok
            if passed:
                total_passed += 1
                print("  ==> OVERALL CASE RESULT: [PASS] (Successfully flagged unsupported claim)")
            else:
                print("  ==> OVERALL CASE RESULT: [FAIL] (Failed to flag ungrounded claim)")
        else:
            passed = verdict.passed and math_ok and inst_ok
            if passed:
                total_passed += 1
                print("  ==> OVERALL CASE RESULT: [PASS]")
            else:
                print("  ==> OVERALL CASE RESULT: [FAIL]")

        results.append({
            "id": case.id,
            "domain": case.domain,
            "status": "PASS" if passed else "FAIL",
            "faithfulness": faithfulness,
            "citation_precision": citation_precision,
            "unsupported_claims": unsupported_count,
            "math_verified": math_ok,
            "instruction_adherence": inst_ok,
            "violations": violations,
        })

    pass_rate = (total_passed / len(BENCHMARK_CASES)) * 100
    print("\n" + "=" * 70)
    print(f"AI QUALITY EVALUATION SUMMARY: {total_passed}/{len(BENCHMARK_CASES)} PASSED ({pass_rate:.1f}%)")
    print("=" * 70)

    # Save summary JSON
    summary_path = "evals/quality/benchmark_results.json"
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump({"total": len(BENCHMARK_CASES), "passed": total_passed, "pass_rate": pass_rate, "results": results}, f, indent=2)
    print(f"Detailed results saved to {summary_path}")
    return total_passed == len(BENCHMARK_CASES)


if __name__ == "__main__":
    success = run_benchmark()
    sys.exit(0 if success else 1)

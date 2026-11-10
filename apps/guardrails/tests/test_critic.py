"""Tests for SALAAR Multi-Dimensional Critic Agent (DEF-009)."""
from apps.guardrails.critic import CriticAgent, CriticVerdict
from apps.pipeline.business_context import extract_business_context


def test_prose_answer_with_unreconciled_numbers_is_advisory_not_blocked():
    """DEF-009: a question is not a budget submission."""
    ctx = extract_business_context("What are the unit economics of a cloud kitchen?")
    ev = CriticAgent.evaluate(
        "A cloud kitchen overview:\n"
        "Cash Reserve: Keep ₹1.5 lakh aside for the first 4 months.\n"
        "Total Monthly Burn: ₹1.8 lakh.",
        context=ctx,
        deliverables=["cost_model"],
        task_type="analysis",
        total_budget=None,
        authoritative_plan=None,
    )
    assert ev.passed is True
    assert ev.verdict is CriticVerdict.WARNING
    assert all(f.severity != "ERROR" for f in ev.findings)
    assert any(f.dimension == "financial" for f in ev.findings)


def test_authoritative_plan_with_unreconciled_numbers_still_blocks():
    """The fail-closed guarantee must not move."""
    ctx = extract_business_context("What are the unit economics of a cloud kitchen?")
    ev = CriticAgent.evaluate(
        "A cloud kitchen overview:\n"
        "Cash Reserve: Keep ₹1.5 lakh aside for the first 4 months.\n"
        "Total Monthly Burn: ₹1.8 lakh.",
        context=ctx,
        deliverables=["cost_model"],
        task_type="analysis",
        total_budget=500000,
        authoritative_plan={"total_budget": 500000, "items": []},
    )
    assert ev.passed is False
    assert ev.verdict is CriticVerdict.BLOCK
    assert any(f.severity == "ERROR" and f.dimension == "financial" for f in ev.findings)


def test_budget_in_question_but_no_plan_is_advisory_not_blocked():
    """DEF-009: '₹5 lakh cloud kitchen' is a question, not a plan submission.

    total_budget alone must never be enough to block prose — only authoritative_plan
    or an explicit structured line-item table is.
    """
    ctx = extract_business_context("Cloud kitchen in Hyderabad with ₹5 lakh budget")
    ev = CriticAgent.evaluate(
        "A cloud kitchen overview:\n"
        "Cash Reserve: Keep ₹1.5 lakh aside for the first 4 months.\n"
        "Total Monthly Burn: ₹1.8 lakh.",
        context=ctx,
        deliverables=["cost_model"],
        task_type="analysis",
        total_budget=500000,
        authoritative_plan=None,
    )
    assert ev.passed is True
    assert ev.verdict is CriticVerdict.WARNING
    assert all(f.severity != "ERROR" for f in ev.findings)
    assert any(f.dimension == "financial" for f in ev.findings)

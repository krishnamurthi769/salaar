"""DEF-CC-019 + DEF-CC-079 (SIGN-49, re-checked on the real model 2026-12-02): when a person gives their own figures,
the answer is worked from them, and the arithmetic is done in code.

Measured before the fix, with questions from a student (campus laundry pickups), a village dairy, a freelancer and the
original 11 Nov cloud-kitchen case:
- DEF-CC-079: any amount in a question laid a template launch plan over the answer as "AUTHORITATIVE ... you MUST
  reproduce": the person's Rs 70,000 running costs were "corrected" to Rs 22,500, a dairy became a "workshop" with an
  invented cash-flow table, and the student's answer was held back for not matching the template.
- DEF-CC-019: with the template gone, the model's own arithmetic still slipped ("643 / 30 = 75 cups a day";
  "476 orders to recover setup" added into a monthly break-even; headlines that disagreed with their own working).
Now no template is used when the person gave their own operating figures, and break-even, profit and payback are
computed by `unit_economics_calculator` and handed to the writer as exact figures. No model in these tests.
"""
import json
from types import SimpleNamespace

import pytest

from apps.agents.tools import REGISTRY, ToolError, _unit_economics_calculator
from apps.pipeline import unit_economics
from apps.pipeline.intent import own_operating_figures

STUDENT = dict(unit_name="pickup", price_per_unit=150, variable_cost_per_unit=90, monthly_fixed_costs=30000,
               setup_cost=120000, expected_units_per_day=30)
DAIRY = dict(unit_name="cup", price_per_unit=40, variable_cost_per_unit=26, monthly_fixed_costs=9000,
             setup_cost=60000, expected_units_per_day=60)
KITCHEN = dict(unit_name="order", price_per_unit=350, contribution_margin_pct="30%", monthly_fixed_costs="70,000",
               setup_cost=500000)
FREELANCER = dict(unit_name="website", price_per_unit=25000, monthly_fixed_costs=18000, expected_units_per_month=3)


# ---------------------------------------------------------------- the calculator (hand-worked answers)
def test_student_breakeven_profit_and_payback():
    r = _unit_economics_calculator(STUDENT)
    assert (r["contribution_per_unit"], r["breakeven_units_per_month"], r["breakeven_units_per_day"]) == (60, 500, 16.7)
    assert (r["monthly_profit"], r["payback_months"]) == (24000, 5.0)


def test_dairy_payback_is_from_profit_after_fixed_costs_not_contribution():
    r = _unit_economics_calculator(DAIRY)
    assert r["breakeven_units_per_day"] == 21.4                  # the model wrote "75 cups a day"
    assert (r["monthly_profit"], r["payback_months"]) == (16200, 3.7)  # 60,000 / 25,200 (contribution only) was wrong


def test_kitchen_has_no_payback_without_a_volume_and_never_adds_setup_into_breakeven():
    r = _unit_economics_calculator(KITCHEN)
    assert (r["breakeven_units_per_month"], r["breakeven_units_per_day"]) == (666.7, 22.2)
    assert round(r["breakeven_revenue_per_month"]) == 233333        # the 11 Nov answer said Rs 2,10,000
    assert r["payback_months"] is None and "expected volume" in r["message"]


def test_a_service_with_no_cost_per_sale_says_so():
    r = _unit_economics_calculator(FREELANCER)
    assert (r["breakeven_units_per_month"], r["monthly_profit"]) == (0.7, 57000)
    assert any("No cost per sale" in a for a in r["assumptions"])


def test_below_breakeven_there_is_no_payback():
    r = _unit_economics_calculator({**DAIRY, "expected_units_per_day": 10})
    assert r["monthly_profit"] < 0 and r["payback_months"] is None and "not earned back" in r["message"]


def test_a_loss_on_every_unit_has_no_breakeven():
    r = _unit_economics_calculator({**DAIRY, "variable_cost_per_unit": 45})
    assert r["breakeven_units_per_month"] is None and "no break-even" in r["message"]


def test_missing_figures_compute_nothing():
    with pytest.raises(ToolError):
        _unit_economics_calculator({"price_per_unit": 40})


def test_it_is_a_registered_read_only_tool():
    assert "unit_economics_calculator" in REGISTRY


# ---------------------------------------------------------------- what the writer is told
class _Router:
    def __init__(self, payload):
        self.payload = payload

    def complete(self, messages, **_kw):
        return SimpleNamespace(text=self.payload if isinstance(self.payload, str) else json.dumps(self.payload),
                               usage=SimpleNamespace(total=10))


def test_the_writer_gets_exact_figures_and_rules():
    text = unit_economics.directive(unit_economics.compute(_Router(KITCHEN), "kitchen question"))
    assert "667 orders a month" in text and "22.2 a day" in text and "₹2,33,333" in text
    assert "Do not recompute" in text and "never replace them" in text and "no self-corrections" in text


def test_unreadable_extraction_computes_nothing():
    assert unit_economics.compute(_Router("not json"), "q") is None
    assert unit_economics.compute(_Router({"price_per_unit": None}), "q") is None


# ---------------------------------------------------------------- when the template launch plan is used
@pytest.mark.parametrize("question", [
    "What is my break-even? I run a biryani cloud kitchen in Pune: Rs 5 lakh setup, Rs 70,000 a month in running "
    "costs, and an average order of Rs 350 at a 30% margin.",
    "Students pay Rs 150 a pickup, it costs me Rs 90 per pickup, and my fixed costs are Rs 30,000 a month.",
    "Our family dairy sells curd at Rs 40 per 500g cup. Milk and packing cost Rs 26 per cup.",
    "I charge Rs 25,000 per website and my monthly costs are Rs 18,000.",
])
def test_own_figures_mean_no_template(question):
    assert own_operating_figures(question)


@pytest.mark.parametrize("question", [
    "I want to start a cloud kitchen in Hyderabad with a budget of ₹5 lakh.",
    "Launch a bike garage in Hyderabad for ₹8 lakh",
    "Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget and give me a 90 day plan",
    "I have Rs 80000 to start a bakery",
])
def test_a_launch_budget_question_keeps_the_starting_split(question):
    assert not own_operating_figures(question)


@pytest.mark.django_db
def test_the_pipeline_lays_no_template_over_own_figures():
    from django.contrib.auth import get_user_model

    from apps.billing.services import TokenService
    from apps.conversations.models import Conversation
    from apps.pipeline.pipeline import ChatPipeline

    user = get_user_model().objects.create_user(email="def-cc-019@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(user)
    conversation = Conversation.objects.create(user=user, title="t")
    events = list(ChatPipeline(agents_enabled=False).run(
        "What is my break-even? I run a biryani cloud kitchen in Pune: Rs 5 lakh setup, Rs 70,000 a month in running "
        "costs, and an average order of Rs 350 at a 30% margin.", owner=user, conversation=conversation,
        skip_clarify=True))
    assert not [d for e, d in events if e == "deliverable" and str(d.get("filename", "")).startswith("blueprint_")]

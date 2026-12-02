"""DEF-CC-001: each specialist does its own part of the request, and a decline cannot spread.

Run 779f4ca5 (stored state): every specialist received the founder's whole mixed request as
its goal, and a shared rule told it to decline anything outside its narrow job. Finance
declined although the ₹5 lakh cost model is its job; Research and Strategy then received
Finance's refusal as "work done by other agents" and copied it; the live answer opened
"This is outside my scope…". Spec: DEF-CC-001_DELEGATION_SPEC.md v0.2 (approved 2026-11-11).
"""
import json
from types import SimpleNamespace

import pytest

from apps.accounts.models import User
from apps.agents.models import AgentRun
from apps.agents.workers import WORKERS, build_worker_messages, run_worker
from apps.llm.types import Completion, Usage
from apps.organisations.models import default_organization_for

# The 779f4ca5 request, and the deliverables its intent recorded.
GOAL = ("I want to start a cloud kitchen in Pune with ₹5 lakh. Give me a market analysis, "
        "a cost model and a 90-day plan.")
DELIVERABLES = ["market_analysis", "cost_model", "ninety_day_plan"]

DECLINE = {
    "status": "completed",
    "summary": "This is outside my scope as the Finance Agent; I only build cost models.",
    "findings": [],
    "evidence": [],
    "risks": ["The request is not mine: it asks for market research and a plan."],
    "tool_requests": [],
}


def _user_message(messages):
    return [m.content for m in messages if m.role == "user"][-1]


def _prompt_text(messages):
    return "\n".join(m.content for m in messages if isinstance(m.content, str))


class _CapturingRouter:
    """Returns a fixed payload and keeps every prompt it was sent."""

    def __init__(self, payload):
        self.payload = payload
        self.sent = []

    def complete(self, messages, **_kwargs):
        self.sent.append(messages)
        return Completion(text=json.dumps(self.payload), usage=Usage(input_tokens=1, output_tokens=1),
                          model="stub", provider="stub")


def _ctx(router, email="delegation@example.com"):
    user = User.objects.create_user(email=email, password="correct-horse-battery-7")
    run = AgentRun.objects.create(owner=user, organization=default_organization_for(user),
                                  goal=GOAL, status="running")
    return SimpleNamespace(router=router, run=run, worker_max_tokens=500,
                           worker_reasoning_effort="off", max_tool_calls=0)


# -- T1: task derivation ---------------------------------------------------------------------

def test_t1_each_worker_is_assigned_only_its_own_deliverables():
    from apps.agents.assignments import TASK_LINES, tasks_for

    assert tasks_for("analysis", DELIVERABLES) == [TASK_LINES["cost_model"]]
    assert tasks_for("retrieval", DELIVERABLES) == [TASK_LINES["market_analysis"]]
    assert tasks_for("strategy", DELIVERABLES) == [TASK_LINES["ninety_day_plan"]]


def test_t1_a_worker_with_several_deliverables_gets_one_line_each_in_order():
    from apps.agents.assignments import TASK_LINES, tasks_for

    assert tasks_for("analysis", ["risk_assessment", "cost_model"]) == [
        TASK_LINES["risk_assessment"], TASK_LINES["cost_model"]]


def test_t1_every_mapped_deliverable_has_a_task_line():
    from apps.agents.assignments import DELIVERABLE_AGENTS, TASK_LINES

    assert set(TASK_LINES) == set(DELIVERABLE_AGENTS)


def test_the_planner_selects_exactly_the_agents_it_did_before():
    """Stop condition in the spec: moving the mapping must not change which agents run."""
    from apps.agents.assignments import DELIVERABLE_AGENTS
    from apps.pipeline.planner import _DELIVERABLE_AGENTS

    assert _DELIVERABLE_AGENTS is DELIVERABLE_AGENTS
    assert _DELIVERABLE_AGENTS == {
        "market_analysis": "retrieval", "competitor_analysis": "retrieval",
        "cost_model": "analysis", "risk_assessment": "analysis",
        "ninety_day_plan": "strategy", "funding_plan": "strategy",
        "go_to_market": "marketing", "legal_compliance": "legal",
        "operations": "operations", "product_roadmap": "product",
        "pitch_deck": "strategy",          # DEF-CC-075 (SIGN-49): added; the ten above are unchanged
    }


# -- T2: the worker's message ----------------------------------------------------------------

def test_t2_finance_is_given_its_cost_model_task_and_the_request_as_context_only():
    from apps.agents.assignments import TASK_LINES

    user = _user_message(build_worker_messages(
        WORKERS["analysis"], {"goal": GOAL, "deliverables": DELIVERABLES}))

    assert user.startswith("Your task:\n- " + TASK_LINES["cost_model"])
    assert "context only" in user
    assert GOAL in user.split("context only", 1)[1]
    # The other specialists' parts are not presented as Finance's task.
    assert TASK_LINES["market_analysis"] not in user
    assert TASK_LINES["ninety_day_plan"] not in user
    assert not user.startswith("Goal:")


# -- T3: a decline rule that can be satisfied --------------------------------------------------

@pytest.mark.parametrize("name", sorted(WORKERS))
def test_t3_the_decline_rule_judges_the_task_not_the_whole_request(name):
    prompt = WORKERS[name].system_prompt()
    assert "If the goal falls outside it" not in prompt
    assert "Decline only if none of your task is within your role" in prompt
    assert "never decline because parts of it are not yours" in prompt
    # The unlawful-request rule is unchanged.
    assert "Never propose, plan or endorse anything unlawful" in prompt


# -- T4: no cascade (AC1) ----------------------------------------------------------------------

@pytest.mark.django_db
def test_t4_a_decline_does_not_reach_any_later_specialist():
    """The 779f4ca5 cascade: Finance declines, Research and Strategy must not see it."""
    router = _CapturingRouter({"status": "completed", "summary": "Demand is rising.",
                               "findings": ["Orders grew 20% [1]"], "evidence": [], "risks": [],
                               "tool_requests": []})
    ctx = _ctx(router)
    state = {"goal": GOAL, "deliverables": DELIVERABLES, "pending_tools": [],
             "worker_results": {"analysis": dict(DECLINE, agent="analysis")}}

    for later in ("retrieval", "strategy"):
        result = run_worker(WORKERS[later], state, ctx)
        assert result["agent"] == later                                   # AC4

    assert len(router.sent) == 2
    for messages in router.sent:
        text = _prompt_text(messages)
        assert DECLINE["summary"] not in text
        assert DECLINE["risks"][0] not in text
        assert "outside my scope" not in text.lower()
        assert "[analysis]" not in text
        assert "Finance Agent" not in text


def test_t4_a_worker_whose_findings_are_empty_is_not_mentioned_at_all():
    messages = build_worker_messages(WORKERS["strategy"], {
        "goal": GOAL, "deliverables": DELIVERABLES,
        "worker_results": {"analysis": dict(DECLINE, agent="analysis")}})
    prior = messages[1].content.split("--- WORK DONE BY OTHER AGENTS IN THIS RUN ---", 1)[1]
    assert prior.strip() == "None yet."


# -- T5: findings are forwarded, summaries and risks are not ---------------------------------

def test_t5_earlier_findings_reach_a_later_specialist_without_summary_or_risks():
    finance = {"agent": "analysis", "status": "completed",
               "summary": "SUMMARY-TEXT-NOT-FORWARDED",
               "findings": ["Setup costs ₹2.1 lakh", "Monthly running costs ₹68,000"],
               "evidence": [], "risks": ["RISK-TEXT-NOT-FORWARDED"]}
    text = _prompt_text(build_worker_messages(WORKERS["strategy"], {
        "goal": GOAL, "deliverables": DELIVERABLES, "worker_results": {"analysis": finance}}))

    assert "Setup costs ₹2.1 lakh" in text
    assert "Monthly running costs ₹68,000" in text
    assert "[analysis]" in text
    assert "SUMMARY-TEXT-NOT-FORWARDED" not in text
    assert "RISK-TEXT-NOT-FORWARDED" not in text


def test_t5_at_most_five_findings_are_forwarded_per_worker():
    finance = {"agent": "analysis", "summary": "", "risks": [],
               "findings": [f"finding-{i}" for i in range(8)]}
    text = _prompt_text(build_worker_messages(WORKERS["strategy"], {
        "goal": GOAL, "worker_results": {"analysis": finance}}))
    assert "finding-4" in text and "finding-5" not in text


# -- T6: fallback for a worker with no mapped deliverable ------------------------------------

def test_t6_a_worker_with_no_mapped_deliverable_is_asked_what_its_role_adds():
    user = _user_message(build_worker_messages(
        WORKERS["legal"], {"goal": "What is my break-even?", "deliverables": ["cost_model"]}))
    assert user.startswith(
        "Your task:\n- Contribute what the Legal & Compliance Agent adds to the founder's request below.")
    assert "What is my break-even?" in user


def test_t6_no_deliverables_at_all_uses_the_fallback():
    user = _user_message(build_worker_messages(WORKERS["retrieval"], {"goal": "Tell me about Pune"}))
    assert "Contribute what the Research Agent adds" in user


# -- T7: the assigned task is recorded (AC4 on the same result) --------------------------------

@pytest.mark.django_db
def test_t7_the_result_records_the_task_the_worker_was_given():
    from apps.agents.assignments import TASK_LINES

    router = _CapturingRouter({"status": "completed", "summary": "Plan ready.",
                               "findings": ["Month 1: kitchen fit-out"], "evidence": [],
                               "risks": [], "tool_requests": []})
    result = run_worker(WORKERS["strategy"], {"goal": GOAL, "deliverables": DELIVERABLES,
                                              "pending_tools": []}, _ctx(router))

    assert result["task"] == [TASK_LINES["ninety_day_plan"]]
    assert result["agent"] == "strategy"                                    # AC4


# -- T8: the composer instruction (D5) -------------------------------------------------------

D5 = ("Never reproduce a specialist's meta-commentary, scope statements, or refusals in the "
      "answer. If a specialist contributed nothing, say nothing about it. The founder asked "
      "about their business, not about which agents ran.")


def test_t8_the_composer_is_told_never_to_repeat_specialist_meta_commentary():
    from apps.pipeline.context import build_messages

    system = build_messages(question="q", evidence=[], agent_summary="analysis: costs")[0].content
    assert D5 in system


def test_t8_the_instruction_is_absent_when_no_specialist_ran():
    from apps.pipeline.context import build_messages

    system = build_messages(question="q", evidence=[])[0].content
    assert D5 not in system

"""The forced deterministic calculation for the Finance agent (CC-A1b).

The live Sarvam-105B test showed the model will not call the tool itself and will even claim
a tool it never ran. So the Finance agent's runway is computed in Python from inputs the
model extracts, the call is recorded, and the authoritative figure is injected into the
answer. Driven here by a scripted stub model — no provider.
"""
import json
from types import SimpleNamespace

import pytest

from apps.accounts.models import User
from apps.agents.models import AgentRun, ToolCall
from apps.agents.workers import WORKERS, run_worker
from apps.llm.types import Completion, Usage
from apps.organisations.models import default_organization_for


def mk():
    return User.objects.create_user(email="forced@example.com", password="correct-horse-9")


def new_run(user, goal):
    return AgentRun.objects.create(
        owner=user, organization=default_organization_for(user), goal=goal, status="running",
    )


def ctx_for(run, router, max_tool_calls=3):
    return SimpleNamespace(router=router, run=run, worker_max_tokens=500,
                           worker_reasoning_effort="off", max_tool_calls=max_tool_calls)


def answer(summary="done", findings=("f",)):
    return {"agent": "analysis", "status": "completed", "summary": summary,
            "findings": list(findings), "evidence": [], "risks": [], "tool_requests": []}


class ScriptedRouter:
    def __init__(self, payloads):
        self.payloads = payloads
        self.calls: list[str] = []

    def complete(self, messages, **_kwargs):
        self.calls.append("\n".join(m.text_content for m in messages))
        payload = self.payloads[min(len(self.calls) - 1, len(self.payloads) - 1)]
        return Completion(text=json.dumps(payload), usage=Usage(input_tokens=1, output_tokens=1),
                          model="stub", provider="stub")


@pytest.mark.django_db
def test_the_runway_is_computed_by_the_tool_not_the_model():
    user = mk()
    run = new_run(user, "I have 7 lakh cash and 60,000 monthly burn — what is my runway?")
    router = ScriptedRouter([
        {"cash_balance": 700000, "monthly_burn": 60000, "monthly_revenue": None, "one_time_capex": None},
        answer(summary="Runway is 11.7 months, per the runway_calculator.",
               findings=["Runway is 11.7 months"]),
    ])
    result = run_worker(WORKERS["analysis"],
                        {"goal": run.goal, "pending_tools": []}, ctx_for(run, router))

    row = ToolCall.objects.filter(run=run, tool="runway_calculator").first()
    assert row is not None and row.status == "done", "the tool must actually run and be recorded"
    forced = [o for o in result["tool_outputs"] if o.get("status") == "forced"]
    assert forced, "the forced calculation must be present in the worker's tool outputs"
    assert forced[0]["output"]["runway_months"] == 11.7  # deterministic, not the model's figure
    # The authoritative figure was injected into the answer prompt (second call).
    assert "11.7" in router.calls[1] or "runway_months" in router.calls[1]
    assert result["status"] == "completed"
    assert len(router.calls) == 2  # extraction, then the answer


@pytest.mark.django_db
def test_string_inputs_from_the_model_are_coerced():
    # The model does not always return numbers as the schema asks; "7,00,000" must still work.
    user = mk()
    run = new_run(user, "Cash is 7 lakh, burn 60,000 a month — what is my runway?")
    router = ScriptedRouter([
        {"cash_balance": "7,00,000", "monthly_burn": "60000", "monthly_revenue": None, "one_time_capex": None},
        answer(summary="11.7 months, per the tool.", findings=["11.7 months"]),
    ])
    result = run_worker(WORKERS["analysis"], {"goal": run.goal, "pending_tools": []}, ctx_for(run, router))

    row = ToolCall.objects.filter(run=run, tool="runway_calculator").first()
    assert row is not None and row.status == "done"
    forced = [o for o in result["tool_outputs"] if o.get("status") == "forced"][0]
    assert forced["output"]["runway_months"] == 11.7


@pytest.mark.django_db
def test_no_numbers_means_no_invented_calculation():
    user = mk()
    run = new_run(user, "I have a budget but have not said how much — help me plan spending.")
    router = ScriptedRouter([
        {"cash_balance": None, "monthly_burn": None, "monthly_revenue": None, "one_time_capex": None},
        answer(summary="General guidance", findings=["f"]),
    ])
    result = run_worker(WORKERS["analysis"],
                        {"goal": run.goal, "pending_tools": []}, ctx_for(run, router))

    assert not ToolCall.objects.filter(run=run, tool="runway_calculator").exists()
    assert result["status"] == "completed"
    assert len(router.calls) == 2  # extraction was attempted (cue words present), then the answer


@pytest.mark.django_db
def test_a_non_financial_goal_does_not_even_try_to_extract():
    user = mk()
    run = new_run(user, "What marketing channels should I test for my bakery?")
    router = ScriptedRouter([answer(summary="Try a WhatsApp group first", findings=["f"])])
    result = run_worker(WORKERS["analysis"],
                        {"goal": run.goal, "pending_tools": []}, ctx_for(run, router))

    # No money/runway cue words, so no extraction call and no tool.
    assert not ToolCall.objects.filter(run=run).exists()
    assert len(router.calls) == 1
    assert result["status"] == "completed"


@pytest.mark.django_db
def test_a_non_finance_agent_has_no_forced_calculation():
    user = mk()
    run = new_run(user, "I have 7 lakh cash and 60,000 burn — sequence my launch milestones.")
    router = ScriptedRouter([answer(summary="plan", findings=["f"])])
    # Strategy has no forced_tools, so the money cue words do not trigger a calculation.
    result = run_worker(WORKERS["strategy"],
                        {"goal": run.goal, "pending_tools": []}, ctx_for(run, router))

    assert not ToolCall.objects.filter(run=run).exists()
    assert len(router.calls) == 1
    assert result["status"] == "completed"

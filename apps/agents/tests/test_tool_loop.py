"""The model-driven tool loop (CC-A1, D-13).

A worker may ask to run a tool; Python validates the request against the agent's
permissions, executes it through the policy that records every call, and feeds the
result back so the answer is grounded in a deterministic tool rather than the model's
own arithmetic. These tests drive the loop with a scripted stub model — no provider.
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
    return User.objects.create_user(email="toolloop@example.com", password="correct-horse-battery-7")


def new_run(user, goal="What is my runway?"):
    return AgentRun.objects.create(
        owner=user, organization=default_organization_for(user), goal=goal, status="running",
    )


def ctx_for(run, router, max_tool_calls=3):
    return SimpleNamespace(
        router=router, run=run, worker_max_tokens=500,
        worker_reasoning_effort="off", max_tool_calls=max_tool_calls,
    )


def answer(tool_requests=None, summary="done", findings=("f",)):
    return {
        "agent": "analysis", "status": "completed", "summary": summary,
        "findings": list(findings), "evidence": [], "risks": [],
        "tool_requests": tool_requests or [],
    }


class ScriptedRouter:
    """Returns scripted worker payloads in order; records the prompt of each call so a test
    can assert a tool's result was actually handed back to the model."""

    def __init__(self, payloads):
        self.payloads = payloads
        self.calls: list[str] = []

    def complete(self, messages, **_kwargs):
        self.calls.append("\n".join(m.text_content for m in messages))
        payload = self.payloads[min(len(self.calls) - 1, len(self.payloads) - 1)]
        return Completion(text=json.dumps(payload), usage=Usage(input_tokens=1, output_tokens=1),
                          model="stub", provider="stub")


@pytest.mark.django_db
def test_a_worker_runs_a_requested_tool_and_the_result_reaches_the_answer():
    # The Operations agent has tools but no forced calculation, so this isolates the
    # model-driven loop: the model asks for a tool, it runs, the result comes back.
    user = mk()
    run = new_run(user, goal="work out the setup cost")
    router = ScriptedRouter([
        answer(tool_requests=[{"tool": "calculator", "args": {"expression": "700000/60000"}}],
               summary="", findings=[]),
        answer(summary="It works out to about 11.67.", findings=["about 11.67"]),
    ])
    result = run_worker(WORKERS["operations"], {"goal": "work out the setup cost", "pending_tools": []},
                        ctx_for(run, router))

    row = ToolCall.objects.filter(run=run, tool="calculator").first()
    assert row is not None, "the requested tool must actually run and be recorded"
    assert row.status == "done"
    # The computed result was fed back into the second model call.
    assert "value" in router.calls[1] or "11.66" in router.calls[1]
    assert any(o["tool"] == "calculator" and o["status"] == "ok" for o in result["tool_outputs"])
    assert result["status"] == "completed"
    assert len(router.calls) == 2  # one request round, then the answer


@pytest.mark.django_db
def test_a_tool_the_agent_may_not_use_is_denied_not_run():
    user = mk()
    run = new_run(user, goal="market?")
    # web_search is not in the Finance agent's tool list.
    router = ScriptedRouter([
        answer(tool_requests=[{"tool": "web_search", "args": {"query": "x"}}], summary="", findings=[]),
        answer(summary="answered without it", findings=["f"]),
    ])
    result = run_worker(WORKERS["analysis"], {"goal": "market?", "pending_tools": []},
                        ctx_for(run, router))

    assert not ToolCall.objects.filter(run=run, tool="web_search").exists()
    assert any(o["tool"] == "web_search" and o["status"] == "denied" for o in result["tool_outputs"])
    assert result["status"] == "completed"


@pytest.mark.django_db
def test_the_tool_loop_is_bounded_and_still_answers():
    user = mk()
    run = new_run(user, goal="loop")
    # A model that always asks for one more calculation.
    router = ScriptedRouter([
        answer(tool_requests=[{"tool": "calculator", "args": {"expression": "2+2"}}],
               summary="capped", findings=["f"]),
    ])
    result = run_worker(WORKERS["analysis"], {"goal": "loop", "pending_tools": []},
                        ctx_for(run, router, max_tool_calls=2))

    assert ToolCall.objects.filter(run=run, tool="calculator").count() == 2  # bounded
    assert len(router.calls) == 3  # two tool rounds, then a forced answer
    assert result["status"] == "completed"


@pytest.mark.django_db
def test_disabling_the_loop_answers_in_one_pass():
    user = mk()
    run = new_run(user, goal="one pass")
    router = ScriptedRouter([
        answer(tool_requests=[{"tool": "calculator", "args": {"expression": "2+2"}}]),
    ])
    result = run_worker(WORKERS["analysis"], {"goal": "one pass", "pending_tools": []},
                        ctx_for(run, router, max_tool_calls=0))

    assert len(router.calls) == 1
    assert not ToolCall.objects.filter(run=run).exists()  # loop off: tool_requests ignored
    assert result["status"] == "completed"

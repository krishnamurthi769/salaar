"""Make real tool calls visible in the agent workspace (CC-A2).

The tools a worker actually ran are surfaced on the live `step` event and can be read back
for a reloaded conversation — only the tools that ran, never a decorative list, and never
raw arguments or output (a safe label only).
"""
import json
import uuid
from types import SimpleNamespace

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.agents.models import AgentRun, ToolCall
from apps.agents.workers import WORKERS, run_worker, tool_events
from apps.billing.services import TokenService
from apps.conversations.models import Conversation, Message
from apps.llm.types import Completion, Usage
from apps.organisations.models import default_organization_for


def mk(name="vis"):
    u = User.objects.create_user(email=f"{name}-{uuid.uuid4().hex[:6]}@example.com", password="pw-123456789")
    TokenService.ensure_signup_grant(u)
    return u


class ScriptedRouter:
    def __init__(self, payloads):
        self.payloads = payloads
        self.calls = []

    def complete(self, messages, **_k):
        self.calls.append(1)
        payload = self.payloads[min(len(self.calls) - 1, len(self.payloads) - 1)]
        return Completion(text=json.dumps(payload), usage=Usage(input_tokens=1, output_tokens=1),
                          model="stub", provider="stub")


def ctx_for(run, router):
    return SimpleNamespace(router=router, run=run, worker_max_tokens=500,
                           worker_reasoning_effort="off", max_tool_calls=2)


# ---- tool_events: the safe per-tool summary --------------------------------------------

def test_tool_events_exposes_only_safe_fields():
    result = {"tool_outputs": [{
        "tool": "runway_calculator", "status": "forced",
        "label": "calculate runway for cash 700000 and burn 60000", "ms": 2,
        "args": {"cash_balance": 700000, "monthly_burn": 60000},  # must NOT leak
        "output": {"runway_months": 11.7},                         # must NOT leak
    }]}
    events = tool_events(result)
    assert events == [{"tool": "runway_calculator", "status": "forced",
                       "label": "calculate runway for cash 700000 and burn 60000", "ms": 2}]
    assert "args" not in events[0] and "output" not in events[0]


def test_tool_events_is_empty_for_a_worker_that_ran_no_tool():
    assert tool_events({"summary": "s", "tool_outputs": []}) == []
    assert tool_events({}) == []


# ---- run_worker records a label and a duration on each real call -----------------------

@pytest.mark.django_db
def test_a_real_tool_call_carries_a_safe_label_and_a_duration():
    user = mk()
    run = AgentRun.objects.create(owner=user, organization=default_organization_for(user),
                                  goal="7 lakh cash, 60k burn, runway?", status="running")
    router = ScriptedRouter([
        {"cash_balance": 700000, "monthly_burn": 60000, "monthly_revenue": None, "one_time_capex": None},
        {"agent": "analysis", "status": "completed", "summary": "ok", "findings": ["f"],
         "evidence": [], "risks": [], "tool_requests": []},
    ])
    result = run_worker(WORKERS["analysis"], {"goal": run.goal, "pending_tools": []}, ctx_for(run, router))
    forced = [o for o in result["tool_outputs"] if o.get("status") == "forced"][0]
    assert forced["label"]  # a human-readable, safe description
    assert "cash" in forced["label"].lower()
    assert "ms" in forced and isinstance(forced["ms"], int)
    assert ToolCall.objects.filter(run=run, tool="runway_calculator").exists()


# ---- the reload endpoint: tenant-scoped, only tools that ran ---------------------------

@pytest.mark.django_db
def test_agent_activity_endpoint_returns_recorded_tools_scoped_to_the_owner():
    owner = mk("owner")
    org = default_organization_for(owner)
    conv = Conversation.objects.create(user=owner, organization=org, title="c")
    msg = Message.objects.create(conversation=conv, role="user", content="runway?", seq=1)
    run = AgentRun.objects.create(owner=owner, organization=org, message=msg, goal="g", status="done")
    ToolCall.objects.create(run=run, tool="runway_calculator", status="done", latency_ms=3)

    client = APIClient()
    client.force_authenticate(user=owner)
    resp = client.get(f"/v1/conversations/{conv.id}/agent-activity")
    assert resp.status_code == 200
    body = resp.json()
    tools = [t for entry in body for t in entry["tools"]]
    assert any(t["tool"] == "runway_calculator" and t["status"] == "done" and t["ms"] == 3 for t in tools)

    stranger = mk("stranger")
    sclient = APIClient()
    sclient.force_authenticate(user=stranger)
    sresp = sclient.get(f"/v1/conversations/{conv.id}/agent-activity")
    assert sresp.status_code in (403, 404)  # never another tenant's activity

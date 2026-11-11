"""DEF-CC-007: a specialist cannot rename itself.

Run 779f4ca5's stored state recorded the Research worker as `"agent": "Finance Agent"` with
Finance's summary word for word: the model copied an earlier worker's JSON, and
`result.setdefault("agent", spec.name)` kept the model's value. Attribution was unreliable,
which hid the decline cascade behind DEF-CC-001. The recorded agent must always be the
worker that actually ran.
"""
import json
from types import SimpleNamespace

import pytest

from apps.accounts.models import User
from apps.agents.models import AgentRun
from apps.agents.workers import WORKERS, run_worker
from apps.llm.types import Completion, Usage
from apps.organisations.models import default_organization_for


class _Router:
    def __init__(self, payload):
        self.payload = payload

    def complete(self, messages, **_kwargs):
        return Completion(text=json.dumps(self.payload), usage=Usage(input_tokens=1, output_tokens=1),
                          model="stub", provider="stub")


def _run_research(payload):
    user = User.objects.create_user(email="identity@example.com", password="correct-horse-battery-7")
    run = AgentRun.objects.create(owner=user, organization=default_organization_for(user),
                                  goal="Analyse the market", status="running")
    ctx = SimpleNamespace(router=_Router(payload), run=run, worker_max_tokens=500,
                          worker_reasoning_effort="off", max_tool_calls=3)
    return run_worker(WORKERS["retrieval"], {"goal": "Analyse the market", "pending_tools": []}, ctx)


def _payload(**extra):
    return {"status": "completed", "summary": "Market is growing.", "findings": ["Demand is up [1]"],
            "evidence": [], "risks": [], "tool_requests": [], **extra}


@pytest.mark.django_db
def test_a_specialist_cannot_record_itself_as_another_agent():
    """The 779f4ca5 case: the Research worker's model output claimed to be the Finance Agent."""
    result = _run_research(_payload(agent="Finance Agent"))
    assert result["agent"] == "retrieval"


@pytest.mark.django_db
def test_the_agent_is_recorded_when_the_model_omits_it():
    result = _run_research(_payload())
    assert result["agent"] == "retrieval"

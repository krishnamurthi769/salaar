"""The chat stream surfaces agent activity, and agent failure is never silent."""
import pytest
from django.contrib.auth import get_user_model

from apps.guardrails.service import GuardService
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline.pipeline import ChatPipeline

QUESTION = "Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget and plan 90 days"


@pytest.fixture
def owner(db):
    from apps.billing.services import TokenService

    account = get_user_model().objects.create_user(email="agents@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(account)
    return account


def _pipeline():
    return ChatPipeline(guard=GuardService(), router=ModelRouter(providers={"fake": FakeProvider()}))


@pytest.mark.django_db
def test_the_stream_reports_agent_steps_and_a_status(owner):
    events = list(_pipeline().run(QUESTION, owner=owner))
    kinds = [event for event, _ in events]
    assert "step" in kinds
    done = next(data for event, data in events if event == "done")
    assert done["agent_status"] == "done"
    assert done["status"] == "done"


@pytest.mark.django_db
def test_agent_failure_is_reported_not_hidden(owner):
    from apps.agents.orchestrator import AgentOrchestrator

    def explode(spec, state, ctx):
        raise RuntimeError("nope")

    pipeline = ChatPipeline(
        guard=GuardService(),
        router=ModelRouter(providers={"fake": FakeProvider()}),
        orchestrator=AgentOrchestrator(
            router=ModelRouter(providers={"fake": FakeProvider()}),
            worker_overrides={"analysis": explode, "retrieval": explode,
                              "strategy": explode, "marketing": explode},
        ),
    )
    events = list(pipeline.run(QUESTION, owner=owner))
    done = next(data for event, data in events if event == "done")
    assert done["agent_status"] == "failed"
    # The user still gets an answer, but the failure is on the wire.
    assert any(event == "token" for event, _ in events)
    assert any(event == "step" and data.get("status") == "failed" for event, data in events)


@pytest.mark.django_db
def test_agents_are_skipped_without_a_company_context():
    events = list(_pipeline().run(QUESTION))
    done = next(data for event, data in events if event == "done")
    assert done["agent_status"] == "skipped"

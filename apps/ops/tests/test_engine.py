"""The engine surface: which models and which agents are actually live."""
import pytest

pytestmark = pytest.mark.django_db


def test_the_engine_report_lists_the_roster_and_the_tiers(user):
    from rest_framework.test import APIClient

    api = APIClient()
    api.force_authenticate(user)
    payload = api.get("/v1/engine").json()

    roles = {agent["role"] for agent in payload["agents"]}
    assert {"Coordinator", "Research Agent", "Finance Agent", "Strategy Agent",
            "Marketing Agent", "Critic"} <= roles
    assert payload["tiers"]["fast"]["provider"]
    assert payload["tiers"]["strong"]["provider"]
    assert set(payload["capabilities"]) >= {"agents", "retrieval", "metering", "verification"}


def test_the_engine_report_admits_when_the_model_is_fake(user):
    from rest_framework.test import APIClient

    api = APIClient()
    api.force_authenticate(user)
    payload = api.get("/v1/engine").json()
    # No real key is configured in the test environment, so it must say so.
    assert payload["using_fake_model"] is True
    assert payload["providers_configured"] == []


def test_the_engine_report_requires_authentication(api_client):
    assert api_client.get("/v1/engine").status_code == 401


def test_the_stream_announces_the_engine_before_any_work(user):
    from apps.llm.providers.fake import FakeProvider
    from apps.llm.router import ModelRouter
    from apps.pipeline.pipeline import ChatPipeline

    pipeline = ChatPipeline(router=ModelRouter(providers={"fake": FakeProvider()}),
                            agents_enabled=False, metering_enabled=False,
                            persist_enabled=False)
    events = list(pipeline.run("Analyse the market for a food delivery startup in Hyderabad",
                               owner=user))
    kinds = [event for event, _ in events]
    assert "engine" in kinds
    assert kinds.index("engine") < kinds.index("token"), "the engine must be announced first"
    payload = dict(events)["engine"]
    assert payload["provider"] and payload["tier"]
    assert any(a["role"] == "Critic" for a in payload["roster"])

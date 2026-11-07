import pytest
from django.urls import reverse

from apps.agents.models import AgentRun
from apps.agents.orchestrator import AgentOrchestrator
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter

PASSWORD = "correct-horse-battery-staple-42"


@pytest.fixture
def authed(api_client, db):
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.create_user(email="runs@example.com", password=PASSWORD)
    token = api_client.post("/v1/auth/login",
                            {"email": user.email, "password": PASSWORD}, format="json").json()["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return api_client, user


@pytest.mark.django_db
def test_run_detail_exposes_the_trace(authed):
    client, user = authed
    events = list(AgentOrchestrator(router=ModelRouter(providers={"fake": FakeProvider()})).run(
        owner=user, goal="g", workers=["retrieval", "analysis"],
        deliverables=["market_analysis", "cost_model"], evidence=[],
    ))
    run_id = events[0][1]["run_id"]
    response = client.get(reverse("run-detail", args=[run_id]))
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "done"
    nodes = {step["node"] for step in body["steps"]}
    assert {"plan", "retrieval", "analysis", "critic", "finalize"} <= nodes


@pytest.mark.django_db
def test_a_run_belonging_to_someone_else_is_not_visible(authed):
    client, _ = authed
    from django.contrib.auth import get_user_model

    other = get_user_model().objects.create_user(email="other2@example.com", password=PASSWORD)
    run = AgentRun.objects.create(owner=other, goal="private")
    assert client.get(reverse("run-detail", args=[run.id])).status_code == 404


@pytest.mark.django_db
def test_resume_endpoint_is_a_no_op_on_a_finished_run(authed):
    client, user = authed
    events = list(AgentOrchestrator(router=ModelRouter(providers={"fake": FakeProvider()})).run(
        owner=user, goal="g", workers=["retrieval"], deliverables=["market_analysis"], evidence=[],
    ))
    response = client.post(reverse("run-resume", args=[events[0][1]["run_id"]]))
    assert response.status_code == 200
    assert response.json()["resumed"] is False


@pytest.mark.django_db
def test_runs_require_authentication(api_client):
    assert api_client.get(reverse("run-detail", args=["00000000-0000-0000-0000-000000000000"])).status_code == 401

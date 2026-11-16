"""The upgrade path on exhaustion, over the real chat stream."""
import pytest
from django.test import override_settings
from django.urls import reverse

from apps.billing.models import Plan
from apps.billing.services import TokenService
from apps.guardrails.service import GuardService
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline.pipeline import ChatPipeline

PASSWORD = "correct-horse-battery-staple-42"
QUESTION = "Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget"


@pytest.fixture
def plans(db):
    """The catalogue seeded by migration 0003."""
    return Plan.objects.get(code="free"), Plan.objects.get(code="pro")


def _pipeline(provider=None):
    return ChatPipeline(guard=GuardService(),
                        router=ModelRouter(providers={"fake": provider or FakeProvider()}),
                        agents_enabled=False)


class _BillableStub(FakeProvider):
    """Served under a real provider's name: DEF-CC-018 (SIGN-15) charges only real-provider usage."""
    name = "sarvam"


@pytest.mark.django_db
def test_an_exhausted_account_is_stopped_with_an_upgrade_path(fresh_user, plans):
    events = list(_pipeline().run(QUESTION, owner=fresh_user))
    kinds = [event for event, _ in events]
    assert kinds == ["limit", "done"], kinds
    limit = events[0][1]
    assert limit["code"] == "tokens_exhausted"
    assert limit["upgrade_options"]
    assert any(option["plan_code"] == "pro" for option in limit["upgrade_options"])
    # Nothing was spent: no retrieval, no model call.
    assert "token" not in kinds


@pytest.mark.django_db
def test_a_funded_account_runs_and_is_charged(fresh_user, plans):
    TokenService.grant(fresh_user, tokens=50_000, reason="signup_grant")
    events = list(_pipeline(_BillableStub()).run(QUESTION, owner=fresh_user))
    usage = next(data for event, data in events if event == "usage")
    assert usage["billable_tokens"] > 0
    assert usage["balance_after"] == 50_000 - usage["billable_tokens"]
    assert TokenService.balance(fresh_user) == 50_000 - usage["billable_tokens"]


@override_settings(PAYMENT_GATEWAY="razorpay", RAZORPAY_WEBHOOK_SECRET="s")
@pytest.mark.django_db
def test_the_chat_endpoint_sends_a_limit_event_over_sse(api_client, fresh_user, plans):
    token = api_client.post("/v1/auth/login",
                            {"email": fresh_user.email, "password": PASSWORD}, format="json").json()["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    response = api_client.post(reverse("chat"), {"message": QUESTION}, format="json")
    body = b"".join(response.streaming_content).decode()
    assert "event: limit" in body
    assert "tokens_exhausted" in body
    assert "upgrade_options" in body
    assert "event: token" not in body


@pytest.mark.django_db
def test_the_usage_endpoint_reports_balance_and_plan(api_client, fresh_user, plans):
    TokenService.grant(fresh_user, tokens=5000, reason="signup_grant")
    TokenService.charge(fresh_user, tokens=1200)
    token = api_client.post("/v1/auth/login",
                            {"email": fresh_user.email, "password": PASSWORD}, format="json").json()["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    response = api_client.get(reverse("usage"))
    assert response.status_code == 200
    body = response.json()
    assert body["balance"] == 3800
    assert body["plan"]["code"] == "free"
    assert body["statement"][0]["delta"] == -1200


@pytest.mark.django_db
def test_usage_requires_authentication(api_client):
    assert api_client.get(reverse("usage")).status_code == 401

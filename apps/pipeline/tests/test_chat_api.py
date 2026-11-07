"""The HTTP surface: authenticated SSE streaming."""
import pytest
from django.urls import reverse

from apps.accounts.models import User

PASSWORD = "correct-horse-battery-staple-42"


@pytest.fixture
def auth_api_client(api_client, db):
    from apps.billing.services import TokenService

    user = User.objects.create_user(email="streamer@example.com", password=PASSWORD)
    TokenService.ensure_signup_grant(user)
    token = api_client.post(
        "/v1/auth/login", {"email": user.email, "password": PASSWORD}, format="json"
    ).json()["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return api_client


def _body(response) -> str:
    return b"".join(response.streaming_content).decode()


@pytest.mark.django_db
def test_chat_requires_authentication(api_client):
    response = api_client.post(reverse("chat"), {"message": "hi"}, format="json")
    assert response.status_code == 401


@pytest.mark.django_db
def test_chat_rejects_an_empty_message(auth_api_client):
    response = auth_api_client.post(reverse("chat"), {"message": "  "}, format="json")
    assert response.status_code == 400
    assert set(response.json()) == {"code", "message", "retryable", "trace_id"}


@pytest.mark.django_db
def test_chat_streams_sse_events(auth_api_client):
    response = auth_api_client.post(
        reverse("chat"),
        {"message": "Analyse the market for a food delivery startup in Hyderabad with 5 lakh budget"},
        format="json",
    )
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/event-stream")
    body = _body(response)
    assert "event: plan" in body
    assert "event: token" in body
    assert "event: done" in body
    assert body.rstrip().endswith("}")


@pytest.mark.django_db
def test_chat_refuses_out_of_scope_over_sse(auth_api_client):
    response = auth_api_client.post(
        reverse("chat"), {"message": "Who won the IPL final?"}, format="json"
    )
    body = _body(response)
    assert "event: refusal" in body
    assert "event: token" not in body

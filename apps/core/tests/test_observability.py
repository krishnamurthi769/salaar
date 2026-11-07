import pytest
from django.urls import reverse


@pytest.mark.django_db
def test_correlation_id_is_generated(client):
    response = client.get(reverse("health"))
    assert response.headers["X-Request-ID"]


@pytest.mark.django_db
def test_inbound_correlation_id_is_preserved(client):
    response = client.get(reverse("health"), headers={"X-Request-ID": "trace-abc-123"})
    assert response.headers["X-Request-ID"] == "trace-abc-123"


@pytest.mark.django_db
def test_error_response_uses_house_shape(client):
    # An unauthenticated call to a protected endpoint must return the standard shape.
    response = client.get("/v1/auth/me")
    body = response.json()
    assert set(body) == {"code", "message", "retryable", "trace_id"}
    assert body["trace_id"]

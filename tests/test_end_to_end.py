"""The Phase 1 exit criterion, as a single traced end-to-end test.

A user signs up, logs in, calls a protected endpoint, and the same correlation id
is visible on the request that the client sent and in the response header.
"""
import pytest
from django.urls import reverse

from apps.accounts.models import User

STRONG_PASSWORD = "correct-horse-battery-staple-42"


@pytest.mark.django_db
def test_signup_login_and_traced_authenticated_request(client):
    # 1. sign up
    signup = client.post(
        reverse("auth-signup"),
        {"email": "journey@example.com", "full_name": "Journey", "password": STRONG_PASSWORD},
        content_type="application/json",
    )
    assert signup.status_code == 201
    assert User.objects.filter(email="journey@example.com").exists()

    # 2. log in
    login = client.post(
        reverse("auth-login"),
        {"email": "journey@example.com", "password": STRONG_PASSWORD},
        content_type="application/json",
    )
    assert login.status_code == 200
    access = login.json()["access"]

    # 3. a traced, authenticated request — the correlation id round-trips
    me = client.get(
        reverse("auth-me"),
        headers={"Authorization": f"Bearer {access}", "X-Request-ID": "e2e-trace-0001"},
    )
    assert me.status_code == 200
    assert me.json()["email"] == "journey@example.com"
    assert me.headers["X-Request-ID"] == "e2e-trace-0001"

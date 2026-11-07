import pytest
from django.urls import reverse

from apps.accounts.models import User, UserSession

STRONG_PASSWORD = "correct-horse-battery-staple-42"


@pytest.mark.django_db
def test_signup_creates_user_and_returns_tokens(client):
    response = client.post(
        reverse("auth-signup"),
        {"email": "Founder@Example.com", "full_name": "Founder", "password": STRONG_PASSWORD},
        content_type="application/json",
    )
    assert response.status_code == 201
    body = response.json()
    assert body["user"]["email"] == "founder@example.com"
    assert body["access"] and body["refresh"]
    assert User.objects.filter(email="founder@example.com").exists()
    assert UserSession.objects.filter(user__email="founder@example.com").count() == 1
    from apps.organisations.models import Organization, default_organization_for
    created_user = User.objects.get(email="founder@example.com")
    org = default_organization_for(created_user)
    assert org is not None, "Signup must provision an organization for the user"
    assert org.role_of(created_user) == Organization.Role.OWNER


@pytest.mark.django_db
def test_signup_rejects_weak_password(client):
    response = client.post(
        reverse("auth-signup"),
        {"email": "weak@example.com", "password": "12345678"},
        content_type="application/json",
    )
    assert response.status_code == 400
    assert set(response.json()) == {"code", "message", "retryable", "trace_id"}


@pytest.mark.django_db
def test_signup_rejects_duplicate_email(client):
    User.objects.create_user(email="dupe@example.com", password=STRONG_PASSWORD)
    response = client.post(
        reverse("auth-signup"),
        {"email": "dupe@example.com", "password": STRONG_PASSWORD},
        content_type="application/json",
    )
    assert response.status_code == 400


@pytest.mark.django_db
def test_login_then_me_returns_the_user(client):
    User.objects.create_user(email="me@example.com", password=STRONG_PASSWORD)
    login = client.post(
        reverse("auth-login"),
        {"email": "me@example.com", "password": STRONG_PASSWORD},
        content_type="application/json",
    )
    assert login.status_code == 200
    access = login.json()["access"]

    me = client.get(reverse("auth-me"), headers={"Authorization": f"Bearer {access}"})
    assert me.status_code == 200
    assert me.json()["email"] == "me@example.com"


@pytest.mark.django_db
def test_me_requires_authentication(client):
    response = client.get(reverse("auth-me"))
    assert response.status_code == 401
    assert response.json()["code"]


@pytest.mark.django_db
def test_refresh_rotates_and_blacklists_the_old_token(client):
    User.objects.create_user(email="rot@example.com", password=STRONG_PASSWORD)
    login = client.post(
        reverse("auth-login"),
        {"email": "rot@example.com", "password": STRONG_PASSWORD},
        content_type="application/json",
    ).json()

    first = client.post(
        reverse("auth-refresh"), {"refresh": login["refresh"]}, content_type="application/json"
    )
    assert first.status_code == 200
    assert first.json()["refresh"] != login["refresh"]

    replay = client.post(
        reverse("auth-refresh"), {"refresh": login["refresh"]}, content_type="application/json"
    )
    assert replay.status_code == 401


@pytest.mark.django_db
def test_logout_revokes_the_session(client):
    User.objects.create_user(email="out@example.com", password=STRONG_PASSWORD)
    login = client.post(
        reverse("auth-login"),
        {"email": "out@example.com", "password": STRONG_PASSWORD},
        content_type="application/json",
    ).json()

    response = client.post(
        reverse("auth-logout"),
        {"refresh": login["refresh"]},
        content_type="application/json",
        headers={"Authorization": f"Bearer {login['access']}"},
    )
    assert response.status_code == 204
    assert UserSession.objects.filter(revoked_at__isnull=True).count() == 0

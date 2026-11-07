import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User

STRONG_PASSWORD = "correct-horse-battery-staple-42"


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def user(db):
    return User.objects.create_user(email="fixture@example.com", password=STRONG_PASSWORD)


@pytest.fixture
def auth_client(api_client, user):
    response = api_client.post(
        "/v1/auth/login",
        {"email": user.email, "password": STRONG_PASSWORD},
        format="json",
    )
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.json()['access']}")
    return api_client

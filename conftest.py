"""Root fixtures, available to every test in the project."""
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User

STRONG_PASSWORD = "correct-horse-battery-staple-42"


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def user(db):
    """A normal signed-up user: they have received the welcome token allowance."""
    from apps.billing.services import TokenService

    account = User.objects.create_user(email="fixture@example.com", password=STRONG_PASSWORD)
    TokenService.ensure_signup_grant(account)
    return account


@pytest.fixture
def fresh_user(db):
    """A user with a zero balance, for tests that assert on exact token arithmetic."""
    return User.objects.create_user(email="fresh@example.com", password=STRONG_PASSWORD)


@pytest.fixture
def auth_client(api_client, user):
    response = api_client.post(
        "/v1/auth/login",
        {"email": user.email, "password": STRONG_PASSWORD},
        format="json",
    )
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {response.json()['access']}")
    return api_client


@pytest.fixture(autouse=True)
def enable_test_simulated_vision(settings):
    """Allows simulated vision provider for tests while keeping production strictly guarded."""
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = True


@pytest.fixture
def second_user(db):
    """A second account, for proving that retrieval never crosses users."""
    return User.objects.create_user(email="second@example.com", password=STRONG_PASSWORD)

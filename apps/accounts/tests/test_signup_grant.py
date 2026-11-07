import pytest
from django.urls import reverse

from apps.billing.models import TokenLedger
from apps.billing.services import TokenService

PASSWORD = "correct-horse-battery-staple-42"


@pytest.mark.django_db
def test_signup_grants_the_welcome_allowance_once(client):
    response = client.post(reverse("auth-signup"),
                           {"email": "new@example.com", "password": PASSWORD},
                           content_type="application/json")
    assert response.status_code == 201

    from django.contrib.auth import get_user_model

    created = get_user_model().objects.get(email="new@example.com")
    assert TokenLedger.objects.filter(user=created, reason="signup_grant").count() == 1
    assert TokenService.balance(created) > 0
    # Signing up twice with the same address cannot double-credit.
    client.post(reverse("auth-signup"),
                {"email": "new@example.com", "password": PASSWORD},
                content_type="application/json")
    assert TokenLedger.objects.filter(user=created, reason="signup_grant").count() == 1

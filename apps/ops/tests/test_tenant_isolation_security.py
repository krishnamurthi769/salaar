"""
Security Audit Tests: Tenant Isolation, API Key Protection, and Tool Sandboxing.
"""

import pytest
from apps.accounts.models import User
from apps.missions.models import Mission


@pytest.mark.django_db
def test_tenant_mission_isolation(api_client):
    """Users cannot view or alter missions owned by other tenants."""
    user_a = User.objects.create_user(email="a@startup.in", password="testpassword123")
    user_b = User.objects.create_user(email="b@startup.in", password="testpassword123")

    mission_a = Mission.objects.create(
        owner=user_a,
        title="Confidential CapEx Plan A",
        status="active",
    )

    # User B authenticates
    api_client.force_authenticate(user=user_b)

    # User B tries to retrieve User A's mission
    response = api_client.get(f"/v1/missions/{mission_a.id}")
    assert response.status_code in (403, 404), "Tenant B must not access Tenant A's confidential mission"


@pytest.mark.django_db
def test_api_keys_never_exposed_in_public_endpoints(api_client):
    """Public intelligence and telemetry endpoints must never leak environment secrets."""
    endpoints = [
        "/v1/intelligence/overview",
        "/v1/intelligence/models",
        "/v1/intelligence/systems",
        "/v1/intelligence/platforms",
        "/v1/intelligence/indic",
        "/v1/intelligence/positioning",
    ]
    for endpoint in endpoints:
        resp = api_client.get(endpoint)
        assert resp.status_code == 200
        content = resp.content.decode("utf-8")
        assert "sk-" not in content
        assert "sarvam_api_key" not in content.lower()
        assert "password" not in content.lower()
        assert "secret_key" not in content.lower()

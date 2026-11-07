import pytest
from django.urls import reverse


@pytest.mark.django_db
def test_health_is_ok(client):
    response = client.get(reverse("health"))
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.django_db
def test_ready_reports_database_up(client):
    response = client.get(reverse("ready"))
    assert response.status_code == 200
    assert response.json()["database"] == "up"

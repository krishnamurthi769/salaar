"""Cost controls and the metrics surface."""
import pytest

from apps.billing.services import TokenService
from apps.ops.cost import CostGuard
from apps.ops.metrics import Registry, registry


@pytest.fixture
def usage_ledger(db):
    def spend(user, tokens):
        TokenService.grant(user, tokens=tokens + 10, reason="adjustment")
        TokenService.charge(user, tokens=tokens)
    return spend


@pytest.mark.django_db
def test_a_healthy_account_is_admitted(user):
    assert CostGuard().check(user).allowed is True


@pytest.mark.django_db
def test_the_global_budget_stops_everyone_when_it_is_gone(user, usage_ledger):
    usage_ledger(user, 5_000)
    decision = CostGuard(global_daily_budget=1_000).check(user)
    assert decision.allowed is False
    assert decision.retry_after_seconds


@pytest.mark.django_db
def test_a_users_hourly_cap_stops_only_that_user(user, fresh_user, usage_ledger):
    usage_ledger(fresh_user, 5_000)
    guard = CostGuard(global_daily_budget=10_000_000, user_hourly_cap=1_000)
    assert guard.check(fresh_user).allowed is False
    assert guard.check(user).allowed is True


@pytest.mark.django_db
def test_a_spend_anomaly_is_recorded_but_does_not_block(user, usage_ledger):
    from apps.ops.models import AuditLog

    usage_ledger(user, 12_000)
    # DEF-CC-066: the floors are set low here on purpose; this test is about "records, does not block".
    decision = CostGuard(global_daily_budget=10_000_000, user_hourly_cap=10_000_000,
                         anomaly_share=0.25, anomaly_min_global=10_000, anomaly_min_users=1).check(user)
    assert decision.allowed is True, "an anomaly is an alarm, not a block"
    assert AuditLog.objects.filter(action="spend_anomaly").exists()


def _people(n):
    from django.contrib.auth import get_user_model
    return [get_user_model().objects.create_user(email=f"cost-{i}@example.com", password="x" * 12) for i in range(n)]


@pytest.mark.django_db
def test_one_ordinary_answer_on_a_quiet_day_is_not_an_anomaly(user, usage_ledger):
    """DEF-CC-066: one answer (about 15,000 tokens) by one of two people used to log ERROR "spend anomaly"."""
    from apps.ops.models import AuditLog

    other = _people(1)[0]
    usage_ledger(other, 3_000)
    usage_ledger(user, 15_000)
    CostGuard(anomaly_share=0.25).check(user)
    assert not AuditLog.objects.filter(action="spend_anomaly").exists()


@pytest.mark.django_db
def test_on_a_real_day_one_person_spending_most_of_it_is_still_flagged(user, usage_ledger):
    from apps.ops.models import AuditLog

    for person in _people(4):
        usage_ledger(person, 20_000)
    usage_ledger(user, 300_000)
    assert CostGuard(anomaly_share=0.25).check(user).allowed is True
    assert AuditLog.objects.filter(action="spend_anomaly").exists()


@pytest.mark.django_db
def test_on_a_real_day_an_ordinary_share_is_not_flagged(user, usage_ledger):
    from apps.ops.models import AuditLog

    for person in _people(6):
        usage_ledger(person, 60_000)
    usage_ledger(user, 40_000)
    CostGuard(anomaly_share=0.25).check(user)
    assert not AuditLog.objects.filter(action="spend_anomaly").exists()


def test_the_registry_renders_prometheus_text():
    local = Registry()
    local.inc("salaar_events_total", 2, event="test")
    local.observe("salaar_layer_latency_seconds", 0.25, layer="generation")
    text = local.render()
    assert 'salaar_events_total{event="test"} 2' in text
    assert 'salaar_layer_latency_seconds_count{layer="generation"} 1' in text
    assert 'quantile="0.95"' in text


def test_percentiles_are_reported():
    local = Registry()
    for value in range(1, 101):
        local.observe("x", float(value))
    assert local.percentile("x", 50) == pytest.approx(51, abs=2)
    assert local.percentile("x", 99) == pytest.approx(100, abs=2)


@pytest.mark.django_db
def test_the_metrics_endpoint_is_staff_only(api_client):
    assert api_client.get("/v1/metrics").status_code == 401


@pytest.mark.django_db
def test_a_staff_user_can_read_metrics(api_client, db):
    from django.contrib.auth import get_user_model

    staff = get_user_model().objects.create_user(
        email="ops@example.com", password="x" * 12, is_staff=True)
    token = api_client.post("/v1/auth/login",
                            {"email": staff.email, "password": "x" * 12}, format="json").json()["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    registry.inc("salaar_events_total", 1, event="test")
    response = api_client.get("/v1/metrics")
    assert response.status_code == 200
    assert b"salaar_events_total" in response.content

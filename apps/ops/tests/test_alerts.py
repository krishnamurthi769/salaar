"""Alerting.

The failure this prevents: a founder at 3am learns about a broken deploy from a confused
customer. The failure it must not create: an alert so noisy it gets muted, because a muted
alert is worse than none.
"""
from __future__ import annotations

import datetime as dt

import pytest
from django.utils import timezone

from apps.agents.models import AgentRun, RunStatus
from apps.ops import alerts
from apps.ops.models import Alert

pytestmark = pytest.mark.django_db


def runs(n, failed=0, minutes_ago=1, now=None):
    """Create n runs, aged relative to `now` so a simulated clock lines up."""
    base = now or timezone.now()
    made = []
    for i in range(n):
        run = AgentRun.objects.create(
            goal="x", status=RunStatus.FAILED if i < failed else RunStatus.DONE)
        AgentRun.objects.filter(pk=run.pk).update(
            created_at=base - dt.timedelta(minutes=minutes_ago))
        made.append(run)
    return made


class TestItFires:
    def test_a_healthy_window_raises_nothing(self, user):
        runs(20, failed=0)
        assert alerts.evaluate() == []
        assert Alert.objects.count() == 0

    def test_a_quarter_failing_fires(self, user):
        runs(20, failed=6)  # 30%
        fired = alerts.evaluate()
        assert len(fired) == 1
        assert fired[0].rule == "answer_failure_rate"
        assert fired[0].severity == Alert.Severity.CRITICAL

    def test_the_message_says_what_to_do(self, user):
        """An alert that only reports a number makes someone go and look."""
        runs(20, failed=6)
        alert = alerts.evaluate()[0]
        assert "failed" in alert.detail
        assert "Check the provider status" in alert.detail

    def test_it_carries_the_numbers_behind_it(self, user):
        runs(20, failed=6)
        alert = alerts.evaluate()[0]
        assert alert.context["total"] == 20
        assert alert.context["failed"] == 6


class TestItStaysQuiet:
    def test_a_small_sample_is_not_a_rate(self, user):
        """1 failure out of 2 is 50%, and it means nothing."""
        runs(2, failed=1)
        assert alerts.evaluate() == []

    def test_the_same_alert_does_not_repeat(self, user):
        """An alert that fires every minute gets muted, and a muted alert is worse."""
        runs(20, failed=6)
        assert len(alerts.evaluate()) == 1
        assert alerts.evaluate() == []
        assert alerts.evaluate() == []
        assert Alert.objects.count() == 1

    def test_it_fires_again_after_the_cooldown(self, user):
        runs(20, failed=6)
        alerts.evaluate()
        later = timezone.now() + dt.timedelta(minutes=31)
        runs(20, failed=6, minutes_ago=1, now=later)
        assert len(alerts.evaluate(now=later)) == 1

    def test_old_failures_do_not_count(self, user):
        """A bad hour yesterday must not keep alerting today."""
        runs(20, failed=20, minutes_ago=120)
        assert alerts.evaluate() == []


class TestDelivery:
    def test_no_webhook_still_records_the_alert(self, user, settings):
        """Development has no webhook. The alert must still be visible."""
        settings.ALERT_WEBHOOK_URL = ""
        runs(20, failed=6)
        alert = alerts.evaluate()[0]
        assert alert.delivered is False
        assert Alert.objects.count() == 1

    def test_a_failed_webhook_does_not_lose_the_alert(self, user, settings, monkeypatch):
        settings.ALERT_WEBHOOK_URL = "https://hooks.example.test/x"
        import httpx

        def boom(*a, **k):
            raise httpx.ConnectError("nope")

        monkeypatch.setattr(httpx, "post", boom)
        runs(20, failed=6)
        alert = alerts.evaluate()[0]
        assert alert.delivered is False
        assert "ConnectError" in alert.delivery_error
        assert Alert.objects.count() == 1, "the alert was lost when delivery failed"

    def test_a_good_webhook_marks_it_delivered(self, user, settings, monkeypatch):
        settings.ALERT_WEBHOOK_URL = "https://hooks.example.test/x"
        import httpx

        sent = {}

        class Ok:
            status_code = 200

            def raise_for_status(self):
                return None

        def post(url, json=None, timeout=None):
            sent.update(json)
            return Ok()

        monkeypatch.setattr(httpx, "post", post)
        runs(20, failed=6)
        alert = alerts.evaluate()[0]
        assert alert.delivered is True
        assert "CRITICAL" in sent["text"]


class TestHealth:
    def test_idle_when_nothing_has_run(self, user):
        assert alerts.health()["state"] == "idle"

    def test_healthy_when_answers_succeed(self, user):
        runs(20, failed=0)
        assert alerts.health()["state"] == "healthy"

    def test_failing_above_a_quarter(self, user):
        runs(20, failed=8)
        report = alerts.health()
        assert report["state"] == "failing"
        assert report["failure_rate"] == 0.4

    def test_degraded_between_ten_and_twenty_five_percent(self, user):
        runs(20, failed=3)
        assert alerts.health()["state"] == "degraded"

    def test_the_endpoint_is_public_and_returns_503_when_failing(self, client, user):
        runs(20, failed=8)
        response = client.get("/v1/ops/health")
        assert response.status_code == 503
        assert response.json()["state"] == "failing"

    def test_it_returns_200_when_healthy(self, client, user):
        runs(20, failed=0)
        assert client.get("/v1/ops/health").status_code == 200

    def test_it_leaks_nothing_personal(self, client, user):
        runs(5, failed=0)
        body = client.get("/v1/ops/health").json()
        assert set(body) == {"state", "window_minutes", "requests", "failed",
                             "failure_rate", "open_alerts", "latest_alert"}

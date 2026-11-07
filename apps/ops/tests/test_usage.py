"""Durable usage, and the public page built from it.

The first question a partner or investor asks is "how much have you actually run?" These
tests pin the two things that make the answer trustworthy: it survives a restart, and it
never leaks a customer.
"""
from __future__ import annotations

import datetime as dt

import pytest
from django.utils import timezone

from apps.agents.models import AgentRun
from apps.ops.models import DailyStat
from apps.ops.usage import public_totals, rollup

pytestmark = pytest.mark.django_db


def make_run(user, *, status="completed", tokens=100, duration=800, language="te-IN",
             when=None):
    run = AgentRun.objects.create(
        owner=user, goal="test", status=status, cost_tokens=tokens,
        duration_ms=duration, language=language,
    )
    if when is not None:
        AgentRun.objects.filter(pk=run.pk).update(created_at=when)
    return run


class TestTheRollup:
    def test_a_day_with_traffic_produces_a_row(self, user):
        make_run(user)
        rows = rollup(timezone.localdate())
        assert len(rows) == 1
        assert rows[0].requests == 1
        assert rows[0].tokens_out == 100

    def test_a_day_with_no_traffic_produces_nothing(self, user):
        """A row of zeroes looks like data and is not."""
        yesterday = timezone.localdate() - dt.timedelta(days=3)
        assert rollup(yesterday) == []
        assert DailyStat.objects.count() == 0

    def test_failures_are_counted_not_hidden(self, user):
        """A usage page that only shows successes is a lie with good typography."""
        make_run(user, status="completed")
        make_run(user, status="failed")
        row = rollup(timezone.localdate())[0]
        assert row.succeeded == 1
        assert row.failed == 1
        assert row.requests == 2

    def test_it_is_safe_to_run_twice(self, user):
        make_run(user)
        rollup(timezone.localdate())
        rollup(timezone.localdate())
        assert DailyStat.objects.count() == 1, "the rollup duplicated the day"

    def test_latency_is_a_percentile_not_a_mean(self, user):
        for duration in (100, 200, 300, 400, 5000):
            make_run(user, duration=duration)
        row = rollup(timezone.localdate())[0]
        assert row.latency_p95_ms == 5000, "the tail was averaged away"
        assert row.latency_p50_ms < row.latency_p95_ms

    def test_languages_are_recorded_so_the_claim_is_countable(self, user):
        make_run(user, language="te-IN")
        make_run(user, language="hi-IN")
        row = rollup(timezone.localdate())[0]
        assert set(row.languages) == {"te-IN", "hi-IN"}


class TestThePublicPage:
    def test_it_says_when_there_is_no_traffic(self, user):
        """Honest by default: an empty page admits it is empty."""
        body = public_totals()
        assert body["has_traffic"] is False
        assert body["requests"] == 0

    def test_it_sums_the_window(self, user):
        make_run(user, tokens=100)
        make_run(user, tokens=250)
        rollup(timezone.localdate())
        body = public_totals(days=7)
        assert body["requests"] == 2
        assert body["tokens"] == 350
        assert body["has_traffic"] is True

    def test_it_carries_no_personal_data(self, user):
        """The numbers were never personal, which is why they are safe to publish."""
        make_run(user)
        rollup(timezone.localdate())
        body = public_totals()
        assert set(body) == {
            "window_days", "provider", "requests", "succeeded", "failed", "tokens",
            "languages", "language_count", "latency_p50_ms", "latency_p95_ms",
            "days_with_traffic", "has_traffic",
        }

    def test_the_endpoint_is_public(self, client, user):
        make_run(user)
        rollup(timezone.localdate())
        response = client.get("/v1/usage/public")
        assert response.status_code == 200
        assert response.json()["provider"] == "sarvam"

    def test_the_window_is_clamped(self, client):
        assert client.get("/v1/usage/public?days=99999").json()["window_days"] == 365
        assert client.get("/v1/usage/public?days=abc").json()["window_days"] == 30

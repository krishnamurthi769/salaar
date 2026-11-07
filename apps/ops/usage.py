"""Durable daily usage, and the public page built from it.

Why this exists: the first question any partner, investor or customer asks is "how much
have you actually run?" An in-process counter cannot answer it — it forgets on every deploy.
These rows can.

Two rules:

- **Aggregate only.** No user ids, no prompts, no document names. The public numbers are
  safe to publish because they were never personal.
- **Honest by default.** If a day had failures, the failure count is in the row. A usage
  page that only shows successes is a lie with good typography.
"""
from __future__ import annotations

import datetime as dt
import logging

from django.db.models import Sum
from django.utils import timezone

from apps.ops.models import DailyStat

logger = logging.getLogger("salaar.ops")

#: The provider this build talks to. Named here so the page can say it plainly.
PROVIDER = "sarvam"


def rollup(day: dt.date | None = None) -> list[DailyStat]:
    """Rebuild one day's row from the run log. Safe to run twice."""
    from apps.agents.models import AgentRun

    day = day or (timezone.localdate() - dt.timedelta(days=1))
    start = timezone.make_aware(dt.datetime.combine(day, dt.time.min))
    end = start + dt.timedelta(days=1)

    runs = AgentRun.objects.filter(created_at__gte=start, created_at__lt=end)
    if not runs.exists():
        # A day with no traffic produces no row — not a row of zeroes pretending to be data.
        return []

    total = runs.count()
    succeeded = runs.filter(status="completed").count()
    durations = sorted(r.duration_ms for r in runs.only("duration_ms") if r.duration_ms)
    tokens = runs.aggregate(total=Sum("cost_tokens"))["total"] or 0

    def pct(values: list[int], p: float) -> int:
        if not values:
            return 0
        index = min(len(values) - 1, int(round((p / 100) * (len(values) - 1))))
        return int(values[index])

    languages = list(
        runs.exclude(language="").values_list("language", flat=True).distinct()[:12]
    )

    stat, _ = DailyStat.objects.update_or_create(
        day=day, provider=PROVIDER, model="",
        defaults={
            "requests": total,
            "succeeded": succeeded,
            "failed": total - succeeded,
            # The ledger does not split input from output per run, so the whole figure is
            # recorded as output rather than inventing a split we cannot defend.
            "tokens_in": 0,
            "tokens_out": tokens,
            "latency_p50_ms": pct(durations, 50),
            "latency_p95_ms": pct(durations, 95),
            "languages": languages,
        },
    )
    logger.info("rolled up", extra={
        "event": "usage_rollup", "day": str(day), "requests": total})
    return [stat]


def backfill(days: int = 30) -> int:
    """Fill the last N days. Used once when the table is introduced."""
    today = timezone.localdate()
    written = 0
    for offset in range(1, days + 1):
        written += len(rollup(today - dt.timedelta(days=offset)))
    return written


def public_totals(days: int = 30) -> dict:
    """The numbers for the 'built on' page. Aggregate, publishable, no PII."""
    since = timezone.localdate() - dt.timedelta(days=days)
    rows = DailyStat.objects.filter(day__gte=since)
    totals = rows.aggregate(
        requests=Sum("requests"), succeeded=Sum("succeeded"),
        failed=Sum("failed"), tokens=Sum("tokens_out"),
    )

    languages: set[str] = set()
    for row in rows:
        languages.update(row.languages or [])

    latest = rows.order_by("-day").first()
    return {
        "window_days": days,
        "provider": PROVIDER,
        "requests": totals["requests"] or 0,
        "succeeded": totals["succeeded"] or 0,
        "failed": totals["failed"] or 0,
        "tokens": totals["tokens"] or 0,
        "languages": sorted(languages),
        "language_count": len(languages),
        "latency_p50_ms": latest.latency_p50_ms if latest else 0,
        "latency_p95_ms": latest.latency_p95_ms if latest else 0,
        "days_with_traffic": rows.count(),
        # Said out loud, because a usage page that hides this is a marketing page.
        "has_traffic": (totals["requests"] or 0) > 0,
    }

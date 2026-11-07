"""Alerting. The difference between an outage you find and one your customer finds.

There are metrics and a usage table, but nothing ever *tells* anyone. A founder at 3am
learns about a broken deployment from a confused WhatsApp message — that is the failure
this file exists to prevent.

Three rules shape the design, learned from every alerting system that gets muted:

1. **Fire on the rate, not the event.** One failed request is normal. A quarter of them
   failing for five minutes is an outage.
2. **Never fire the same alert twice in a row.** An alert that repeats every minute gets
   muted, and a muted alert is worse than none. Each rule has a cooldown.
3. **Say what to do.** An alert reading "error rate 27%" makes someone go and look. One
   reading "27% of answers failed in the last 5 minutes; the provider may be down" is
   actionable at 3am.
"""
from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass

import httpx
from django.conf import settings
from django.utils import timezone

logger = logging.getLogger("salaar.alerts")


from apps.ops.models import Alert  # noqa: E402  (defined with the other models)


@dataclass(frozen=True)
class Rule:
    name: str
    severity: str
    title: str
    #: Share of requests that may fail before this fires, 0-1.
    threshold: float
    #: How far back to look, in minutes.
    window_minutes: int
    #: Do not fire again within this many minutes, however bad things are.
    cooldown_minutes: int
    #: What the person reading it should actually do.
    action: str
    #: Below this many requests the rate is meaningless — 1 of 2 is not 50% of anything.
    minimum_requests: int = 5


RULES: tuple[Rule, ...] = (
    Rule(
        name="answer_failure_rate",
        severity=Alert.Severity.CRITICAL,
        title="Answers are failing",
        threshold=0.25,
        window_minutes=10,
        cooldown_minutes=30,
        action=("Check the provider status and the last few runs. If the provider is up, "
                "the likely causes are an expired key, a rate limit, or a bad deploy."),
    ),
    Rule(
        name="answer_failure_rate_slow",
        severity=Alert.Severity.WARNING,
        title="A growing share of answers are failing",
        threshold=0.10,
        window_minutes=30,
        cooldown_minutes=60,
        action=("Not an outage yet. Look at which stage is failing — the logs carry the "
                "stage name — before it becomes one."),
    ),
)


def _window_counts(rule: Rule, now: dt.datetime) -> tuple[int, int]:
    """(total, failed) over the rule's window."""
    from apps.agents.models import AgentRun, RunStatus

    since = now - dt.timedelta(minutes=rule.window_minutes)
    runs = AgentRun.objects.filter(created_at__gte=since)
    total = runs.count()
    failed = runs.filter(status=RunStatus.FAILED).count()
    return total, failed


def _recently_fired(rule: Rule, now: dt.datetime) -> bool:
    since = now - dt.timedelta(minutes=rule.cooldown_minutes)
    return Alert.objects.filter(rule=rule.name, fired_at__gte=since).exists()


def _deliver(alert: Alert) -> None:
    """Send the alert. A failed webhook must not lose the alert."""
    url = getattr(settings, "ALERT_WEBHOOK_URL", "")
    if not url:
        # No webhook configured is a legitimate state — development, a first install.
        # The alert is still recorded, so it is visible in the admin and in the API.
        logger.warning("alert recorded but no ALERT_WEBHOOK_URL is set",
                       extra={"event": "alert_undelivered", "rule": alert.rule})
        return

    body = {
        "text": f"[{alert.severity.upper()}] {alert.title}\n\n{alert.detail}",
        "rule": alert.rule,
        "severity": alert.severity,
        "context": alert.context,
        "fired_at": alert.fired_at.isoformat(),
    }
    try:
        response = httpx.post(url, json=body, timeout=10.0)
        response.raise_for_status()
        alert.delivered = True
        alert.save(update_fields=["delivered", "delivery_error"])
    except Exception as exc:  # noqa: BLE001 - delivery must never raise into the caller
        alert.delivery_error = f"{type(exc).__name__}: {exc}"[:300]
        alert.save(update_fields=["delivered", "delivery_error"])
        logger.exception("alert delivery failed", extra={"rule": alert.rule})


def evaluate(now: dt.datetime | None = None) -> list[Alert]:
    """Check every rule. Returns the alerts that fired, usually none."""
    now = now or timezone.now()
    fired: list[Alert] = []

    # Most severe first. Once a rule fires, the less severe rules describe the same
    # situation less urgently — firing both is two alerts for one problem, which is how
    # an alerting system teaches people to ignore it.
    covered = False
    for rule in sorted(RULES, key=lambda r: r.threshold, reverse=True):
        total, failed = _window_counts(rule, now)
        if total < rule.minimum_requests:
            continue
        rate = failed / total
        if rate < rule.threshold:
            continue
        if covered:
            continue
        if _recently_fired(rule, now):
            covered = True  # already told them, more severely or not
            continue

        alert = Alert.objects.create(
            rule=rule.name,
            severity=rule.severity,
            title=rule.title,
            detail=(
                f"{failed} of {total} answers failed in the last "
                f"{rule.window_minutes} minutes ({rate:.0%}).\n\n{rule.action}"
            ),
            context={"total": total, "failed": failed, "rate": round(rate, 3),
                     "window_minutes": rule.window_minutes},
        )
        _deliver(alert)
        fired.append(alert)
        covered = True
        logger.error("alert fired", extra={
            "event": "alert_fired", "rule": rule.name, "rate": round(rate, 3)})

    return fired


def health() -> dict:
    """A single call that answers 'is it working right now?'."""
    from apps.agents.models import AgentRun, RunStatus

    now = timezone.now()
    recent = AgentRun.objects.filter(created_at__gte=now - dt.timedelta(minutes=15))
    total = recent.count()
    failed = recent.filter(status=RunStatus.FAILED).count()

    open_alerts = Alert.objects.filter(
        fired_at__gte=now - dt.timedelta(hours=24), acknowledged_at__isnull=True)

    if total == 0:
        state = "idle"
    elif failed / total >= 0.25:
        state = "failing"
    elif failed / total >= 0.10:
        state = "degraded"
    else:
        state = "healthy"

    return {
        "state": state,
        "window_minutes": 15,
        "requests": total,
        "failed": failed,
        "failure_rate": round(failed / total, 3) if total else 0.0,
        "open_alerts": open_alerts.count(),
        "latest_alert": (
            {"rule": open_alerts.first().rule, "title": open_alerts.first().title,
             "fired_at": open_alerts.first().fired_at}
            if open_alerts.exists() else None
        ),
    }

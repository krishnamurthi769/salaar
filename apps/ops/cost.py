"""Cost controls at scale.

Two limits and one alarm, all evaluated before a request is allowed to spend:

  * a **global** daily token budget, so a runaway loop cannot bill without bound;
  * a per-user **hourly** cap, so one account cannot monopolise the service;
  * an **anomaly** alarm when a single user's share of today's spend looks wrong.

The alarm does not block. It records and shouts, because a false positive that
stops a paying customer is worse than a late warning.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

from apps.billing.models import TokenLedger
from apps.billing.services import audit

logger = logging.getLogger("salaar.cost")

USAGE = TokenLedger.Reason.USAGE


def _spent(*, since, user=None) -> int:
    queryset = TokenLedger.objects.filter(reason=USAGE, created_at__gte=since)
    if user is not None:
        queryset = queryset.filter(user=user)
    total = queryset.aggregate(total=Sum("delta"))["total"] or 0
    return abs(int(total))


@dataclass
class CostDecision:
    allowed: bool
    reason: str = ""
    retry_after_seconds: int | None = None

    def as_dict(self) -> dict:
        return {"allowed": self.allowed, "reason": self.reason,
                "retry_after_seconds": self.retry_after_seconds}


class CostGuard:
    def __init__(self, *, global_daily_budget: int | None = None,
                 user_hourly_cap: int | None = None,
                 anomaly_share: float | None = None,
                 anomaly_min_global: int | None = None,
                 anomaly_min_users: int | None = None) -> None:
        # DEF-CC-066: the floors under which a share is not a signal (see _check_anomaly).
        self.anomaly_min_global = (
            getattr(settings, "COST_ANOMALY_MIN_GLOBAL_TOKENS", 300_000) if anomaly_min_global is None
            else anomaly_min_global
        )
        self.anomaly_min_users = (
            getattr(settings, "COST_ANOMALY_MIN_USERS", 3) if anomaly_min_users is None else anomaly_min_users
        )
        self.global_daily_budget = (
            settings.GLOBAL_DAILY_TOKEN_BUDGET if global_daily_budget is None else global_daily_budget
        )
        self.user_hourly_cap = (
            settings.USER_HOURLY_TOKEN_CAP if user_hourly_cap is None else user_hourly_cap
        )
        self.anomaly_share = (
            settings.COST_ANOMALY_USER_SHARE if anomaly_share is None else anomaly_share
        )

    def check(self, user) -> CostDecision:
        now = timezone.now()

        if self.global_daily_budget:
            spent_today = _spent(since=now - timedelta(days=1))
            if spent_today >= self.global_daily_budget:
                logger.error("global budget exhausted", extra={
                    "event": "cost_global_exhausted", "spent": spent_today})
                return CostDecision(False, "The service has reached its daily token budget.",
                                    retry_after_seconds=3600)

        if self.user_hourly_cap:
            spent_hour = _spent(since=now - timedelta(hours=1), user=user)
            if spent_hour >= self.user_hourly_cap:
                logger.warning("user hourly cap reached", extra={
                    "event": "cost_user_capped", "spent": spent_hour})
                return CostDecision(False, "You have reached your hourly usage limit.",
                                    retry_after_seconds=900)

        self._check_anomaly(user, now)
        return CostDecision(True)

    def _check_anomaly(self, user, now) -> None:
        """Shout, do not block: a false positive that stops a customer is worse.

        DEF-CC-066 (SIGN-49): a share of today's spend means something only on a real day of use. With a floor of
        10,000 tokens (less than one answer) and a handful of people, nearly every answer logged an ERROR "spend
        anomaly" and wrote an audit record (Phase C QA, 2026-12-01/02). The alarm now needs at least
        COST_ANOMALY_MIN_GLOBAL_TOKENS spent today by at least COST_ANOMALY_MIN_USERS people.
        """
        if not self.anomaly_share:
            return
        since = now - timedelta(days=1)
        global_today = _spent(since=since)
        if global_today < self.anomaly_min_global:
            return
        active = (TokenLedger.objects.filter(reason=USAGE, created_at__gte=since)
                  .values("user").distinct().count())
        if active < self.anomaly_min_users:
            return
        user_today = _spent(since=now - timedelta(days=1), user=user)
        share = user_today / global_today
        if share >= self.anomaly_share:
            logger.error("spend anomaly", extra={
                "event": "cost_anomaly", "share": round(share, 3), "user_tokens": user_today})
            audit(actor=user, action="spend_anomaly", target=str(user.id),
                  data={"share": round(share, 3), "user_tokens": user_today,
                        "global_tokens": global_today})

    def report(self) -> dict:
        now = timezone.now()
        return {
            "spent_today": _spent(since=now - timedelta(days=1)),
            "global_daily_budget": self.global_daily_budget,
            "user_hourly_cap": self.user_hourly_cap,
            "anomaly_share": self.anomaly_share,
        }

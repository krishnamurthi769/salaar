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
                 anomaly_share: float | None = None) -> None:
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
        """Shout, do not block: a false positive that stops a customer is worse."""
        if not self.anomaly_share:
            return
        global_today = _spent(since=now - timedelta(days=1))
        if global_today < 10_000:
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

"""Token accounting, entitlements and subscription lifecycle.

The ledger is append-only and the balance is stored on each row, so a statement is
reconstructable and a balance read is O(1). Every append happens inside a
transaction that locks the user row, so two concurrent charges cannot both read the
same opening balance.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.billing.models import Plan, Subscription, TokenLedger
from apps.ops.models import AuditLog

logger = logging.getLogger("salaar.billing")

DEFAULT_PLAN_CODE = "free"


# ------------------------------------------------------------------ audit
def audit(*, actor, action: str, target: str = "", data: dict | None = None,
          correlation_id: str = "") -> AuditLog:
    """Every money-moving action leaves a record with an actor and a timestamp."""
    return AuditLog.objects.create(
        actor=actor, action=action, target=target[:200],
        correlation_id=correlation_id[:64], data=data or {},
    )


# ------------------------------------------------------------------ ledger
class TokenService:
    """The only writer of the ledger."""

    @staticmethod
    def balance(user) -> int:
        """Current balance. O(1) from the latest row, falling back to a sum."""
        latest = (
            TokenLedger.objects.filter(user=user)
            .order_by("-created_at", "-id")
            .values_list("balance_after", flat=True)
            .first()
        )
        if latest is not None:
            return int(latest)
        total = TokenLedger.objects.filter(user=user).aggregate(total=Sum("delta"))["total"]
        return int(total or 0)

    @staticmethod
    @transaction.atomic
    def append(user, *, delta: int, reason: str, ref_run=None, note: str = "",
               organization=None, idem_key: str = "") -> TokenLedger:
        """Append one ledger row. Locks the user row so the balance cannot race.

        When `idem_key` is given, the charge is written at most once: a retry (or a
        crash-and-replay) that supplies the same key returns the original row instead
        of charging again. The row lock serialises same-user writes; the partial
        unique constraint on (user, idem_key) is the durable cross-process backstop.
        """
        get_user_model().objects.select_for_update().filter(pk=user.pk).first()
        if idem_key:
            existing = TokenLedger.objects.filter(user=user, idem_key=idem_key).first()
            if existing is not None:
                logger.info("ledger idempotent replay", extra={
                    "event": "ledger_idem_hit", "idem_key": idem_key, "reason": reason})
                return existing
        opening = TokenService.balance(user)
        if organization is None:
            from apps.organisations.models import default_organization_for

            organization = default_organization_for(user)
        try:
            with transaction.atomic():
                entry = TokenLedger.objects.create(
                    user=user, organization=organization, delta=delta, reason=reason,
                    balance_after=opening + delta, ref_run=ref_run, note=note[:200],
                    idem_key=idem_key,
                )
        except IntegrityError:
            # A concurrent writer won the race on the same (user, idem_key): return theirs.
            if idem_key:
                existing = TokenLedger.objects.filter(user=user, idem_key=idem_key).first()
                if existing is not None:
                    return existing
            raise
        logger.info("ledger", extra={"event": "ledger_append", "reason": reason,
                                     "delta": delta, "balance_after": entry.balance_after})
        return entry

    @classmethod
    def grant(cls, user, *, tokens: int, reason: str, note: str = "", ref_run=None):
        if tokens <= 0:
            return None
        entry = cls.append(user, delta=tokens, reason=reason, note=note, ref_run=ref_run)
        audit(actor=user, action="tokens_granted", target=str(user.id),
              data={"tokens": tokens, "reason": reason})
        return entry

    @classmethod
    def charge(cls, user, *, tokens: int, ref_run=None, note: str = "", idem_key: str = ""):
        """Charge usage. A zero or negative charge is a no-op, never a credit.

        `idem_key` ties the charge to one logical operation so a retried or replayed
        request cannot double-charge (see `append`).
        """
        if tokens <= 0:
            return None
        return cls.append(user, delta=-tokens, reason=TokenLedger.Reason.USAGE,
                          ref_run=ref_run, note=note, idem_key=idem_key)

    @classmethod
    def ensure_signup_grant(cls, user):
        """Grant the welcome allowance exactly once."""
        if TokenLedger.objects.filter(user=user, reason=TokenLedger.Reason.SIGNUP_GRANT).exists():
            return None
        return cls.grant(user, tokens=settings.TOKENS_SIGNUP_GRANT,
                         reason=TokenLedger.Reason.SIGNUP_GRANT, note="Welcome allowance")

    @staticmethod
    def statement(user, *, limit: int = 20) -> list[dict]:
        rows = TokenLedger.objects.filter(user=user)[:limit]
        return [
            {"delta": r.delta, "reason": r.reason, "balance_after": r.balance_after,
             "note": r.note, "created_at": r.created_at.isoformat()}
            for r in rows
        ]


# ------------------------------------------------------------------ entitlements
@dataclass
class Entitlements:
    plan_code: str
    plan_name: str
    token_quota: int
    rate_limit_per_min: int
    features: list[str] = field(default_factory=list)
    subscription_status: str | None = None
    period_end: str | None = None
    balance: int = 0

    @property
    def exhausted(self) -> bool:
        return self.balance <= 0


def free_plan() -> Plan | None:
    return Plan.objects.filter(code=DEFAULT_PLAN_CODE, is_active=True).first()


def live_subscription(user) -> Subscription | None:
    return (
        Subscription.objects.filter(user=user, status__in=Subscription.LIVE_STATUSES)
        .select_related("plan")
        .first()
    )


def resolve_entitlements(user) -> Entitlements:
    subscription = live_subscription(user)
    plan = subscription.plan if subscription else free_plan()
    return Entitlements(
        plan_code=plan.code if plan else "none",
        plan_name=plan.name if plan else "No plan",
        token_quota=plan.token_quota if plan else 0,
        rate_limit_per_min=plan.rate_limit_per_min if plan else 0,
        features=list(plan.features) if plan else [],
        subscription_status=subscription.status if subscription else None,
        period_end=subscription.period_end.isoformat() if subscription else None,
        balance=TokenService.balance(user),
    )


def upgrade_options(current_code: str) -> list[dict]:
    """The plans a user could move to — this is what an exhausted user is shown."""
    plans = Plan.objects.filter(is_active=True).exclude(code=current_code)
    return [
        {"plan_code": p.code, "name": p.name, "price_inr": str(p.price_inr),
         "token_quota": p.token_quota}
        for p in plans
    ]


# ------------------------------------------------------------------ subscriptions
@transaction.atomic
def activate_subscription(user, plan: Plan, *, gateway_ref: str = "",
                          period_days: int | None = None) -> Subscription:
    """Make `plan` the user's live subscription, closing whatever was live before.

    Only one live subscription may exist per user (a partial unique index enforces
    it), so the old one is closed inside the same transaction.
    """
    period_days = period_days or settings.BILLING_PERIOD_DAYS
    now = timezone.now()

    Subscription.objects.filter(
        user=user, status__in=Subscription.LIVE_STATUSES
    ).update(status=Subscription.Status.CANCELED, canceled_at=now, updated_at=now)

    subscription = Subscription.objects.create(
        user=user, plan=plan, status=Subscription.Status.ACTIVE,
        period_start=now, period_end=now + timedelta(days=period_days),
        gateway_ref=gateway_ref[:128],
    )
    audit(actor=user, action="subscription_activated", target=str(user.id),
          data={"plan": plan.code, "gateway_ref": gateway_ref})
    logger.info("subscription activated", extra={"event": "subscription_activated",
                                                 "plan": plan.code})
    return subscription

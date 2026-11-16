"""Plans, subscriptions, the token ledger, payments and webhook dedupe.

Money is never modelled in a vector store, and card data is never stored here —
the gateway vaults it. Every write path that moves money or tokens is designed to
be idempotent (unique keys below).
"""
from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.core.models import TimeStampedModel


class Plan(TimeStampedModel):
    """A subscription tier. Prices are in paise-free INR decimals."""

    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=64)
    price_inr = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    token_quota = models.PositiveIntegerField(default=0, help_text="Tokens included per period.")
    features = models.JSONField(default=list, blank=True)
    rate_limit_per_min = models.PositiveIntegerField(default=60)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "billing_plan"
        ordering = ("sort_order", "price_inr")

    def __str__(self) -> str:
        return f"{self.name} (₹{self.price_inr})"

    @property
    def amount_paise(self) -> int:
        """Razorpay bills in paise."""
        return int(self.price_inr * 100)


class Subscription(TimeStampedModel):
    class Status(models.TextChoices):
        TRIALING = "trialing", "Trialing"
        ACTIVE = "active", "Active"
        PAST_DUE = "past_due", "Past due"
        CANCELED = "canceled", "Canceled"
        EXPIRED = "expired", "Expired"

    LIVE_STATUSES = ("trialing", "active", "past_due")

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="subscriptions")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="subscriptions")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.TRIALING)
    period_start = models.DateTimeField(default=timezone.now)
    period_end = models.DateTimeField()
    gateway_ref = models.CharField(max_length=128, blank=True)
    canceled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "billing_subscription"
        ordering = ("-created_at",)
        constraints = [
            # At most one live subscription per user. A partial unique index works on
            # PostgreSQL (primary) and SQLite (tests).
            models.UniqueConstraint(
                fields=["user"],
                condition=Q(status__in=["trialing", "active", "past_due"]),
                name="one_live_subscription_per_user",
            )
        ]

    def __str__(self) -> str:
        return f"{self.user_id} → {self.plan.code} ({self.status})"

    @property
    def is_live(self) -> bool:
        return self.status in self.LIVE_STATUSES


class TokenLedger(TimeStampedModel):
    """Append-only ledger. The balance is derived from the sum of deltas.

    Never mutate a row: corrections are new rows. `balance_after` is stored so a
    user-facing statement is reconstructable without a full scan.
    """

    #: The tenant boundary. Every read filters on this — see apps/organisations.
    organization = models.ForeignKey(
        "organisations.Organization", on_delete=models.CASCADE,
        related_name="+", null=True, blank=True, db_index=True,
    )

    class Reason(models.TextChoices):
        SIGNUP_GRANT = "signup_grant", "Signup grant"
        USAGE = "usage", "Usage"
        PURCHASE = "purchase", "Purchase"
        REFUND = "refund", "Refund"
        ADJUSTMENT = "adjustment", "Adjustment"

    class UsageBasis(models.TextChoices):
        """DEF-CC-018 v0.3 amendment 1 (SIGN-15): how the row's token count was made."""
        MEASURED = "measured", "Measured"        # reported by the provider, or an exact grant
        ESTIMATED = "estimated", "Estimated"     # the script-aware estimate (the provider reported nothing)
        MIXED = "mixed", "Mixed"                 # some calls measured, some estimated
        UNKNOWN = "unknown", "Unknown"           # usage written before this field existed; never guessed

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="token_ledger")
    delta = models.IntegerField(help_text="Positive credits, negative usage.")
    reason = models.CharField(max_length=20, choices=Reason.choices)
    balance_after = models.IntegerField()
    ref_run = models.ForeignKey("agents.AgentRun", null=True, blank=True,
                                on_delete=models.SET_NULL, related_name="ledger_entries")
    note = models.CharField(max_length=200, blank=True)
    #: Ties a usage charge to one logical operation. A second charge with the same key is
    #: refused by the unique constraint below, so a retry or crash cannot double-charge.
    idem_key = models.CharField(max_length=200, blank=True, default="")
    #: FLAKY-01 (SIGN-14): the user's own running order, 1, 2, 3, ... assigned inside `append()`'s transaction.
    #: Ids are random UUIDs and timestamps can tie or step backwards, so "latest" is the highest seq, never a time.
    seq = models.PositiveBigIntegerField()
    usage_basis = models.CharField(max_length=10, choices=UsageBasis.choices, default=UsageBasis.MEASURED)

    class Meta:
        db_table = "billing_token_ledger"
        ordering = ("-seq",)
        indexes = [models.Index(fields=["user", "-seq"], name="billing_ledger_user_seq_idx")]
        constraints = [
            # At most one charge per (user, idempotency key). Partial so the empty default
            # never collides. Works on PostgreSQL (primary) and SQLite (tests).
            models.UniqueConstraint(
                fields=["user", "idem_key"],
                condition=Q(idem_key__gt=""),
                name="unique_usage_charge_per_idem_key",
            ),
            # FLAKY-01: one row per (user, seq). Two writers that compute the same seq cannot both commit; the loser
            # retries in `append()`, so the sequence has no duplicates and (rolled-back attempts) no gaps.
            models.UniqueConstraint(fields=["user", "seq"], name="unique_ledger_seq_per_user"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} {self.delta:+d} ({self.reason})"


class Payment(TimeStampedModel):
    """A gateway payment record. No card data is ever stored — the gateway vaults it."""

    class Status(models.TextChoices):
        CREATED = "created", "Created"
        AUTHORIZED = "authorized", "Authorized"
        CAPTURED = "captured", "Captured"
        FAILED = "failed", "Failed"
        REFUNDED = "refunded", "Refunded"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="payments")
    plan = models.ForeignKey(Plan, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="payments")
    gateway = models.CharField(max_length=32, default="razorpay")
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    currency = models.CharField(max_length=3, default="INR")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.CREATED)
    idem_key = models.CharField(max_length=128, unique=True,
                                help_text="Idempotency key; replays return the original record.")
    gateway_order_id = models.CharField(max_length=128, blank=True)
    gateway_payment_id = models.CharField(max_length=128, blank=True)
    raw_webhook = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "billing_payment"
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"{self.gateway}:{self.idem_key} ({self.status})"


class ProcessedWebhook(TimeStampedModel):
    """Webhook dedupe. A gateway will redeliver; the effect must happen once."""

    gateway = models.CharField(max_length=32, default="razorpay")
    event_id = models.CharField(max_length=200, unique=True)
    event_type = models.CharField(max_length=100, blank=True)
    payload = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "billing_processed_webhook"
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"{self.gateway}:{self.event_id}"

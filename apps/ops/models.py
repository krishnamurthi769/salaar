"""Evaluation results and the append-only audit log."""
from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class Evaluation(TimeStampedModel):
    """One scored metric for one agent run — the substrate for regression tracking."""

    run = models.ForeignKey("agents.AgentRun", null=True, blank=True,
                            on_delete=models.SET_NULL, related_name="evaluations")
    metric = models.CharField(max_length=64, help_text="e.g. faithfulness, task_completion")
    score = models.FloatField()
    dataset_version = models.CharField(max_length=64, blank=True)

    class Meta:
        db_table = "ops_evaluation"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["metric", "-created_at"])]


class AuditLog(TimeStampedModel):
    """Append-only record of sensitive actions: who did what, when, from where."""

    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                              on_delete=models.SET_NULL, related_name="audit_logs")
    action = models.CharField(max_length=100)
    target = models.CharField(max_length=200, blank=True)
    correlation_id = models.CharField(max_length=64, blank=True, db_index=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    data = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "ops_audit_log"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["actor", "-created_at"])]

    def save(self, *args, **kwargs):
        if self.pk and AuditLog.objects.filter(pk=self.pk).exists():
            raise ValueError("AuditLog rows are append-only and cannot be modified.")
        return super().save(*args, **kwargs)


class DailyStat(TimeStampedModel):
    """One row per day: the numbers a partnership or an investor asks for.

    The in-process registry in `metrics.py` is for a load balancer — it dies on restart and
    knows nothing about yesterday. These rows are durable, so "how much have you actually
    run?" has an answer that survives a deploy.

    Deliberately aggregate: no user ids, no message text, no prompts. It is safe to publish
    and it cannot leak a customer.
    """

    day = models.DateField(db_index=True)
    provider = models.CharField(max_length=32, default="sarvam")
    model = models.CharField(max_length=64, blank=True, default="")

    requests = models.PositiveIntegerField(default=0)
    succeeded = models.PositiveIntegerField(default=0)
    failed = models.PositiveIntegerField(default=0)
    tokens_in = models.PositiveBigIntegerField(default=0)
    tokens_out = models.PositiveBigIntegerField(default=0)

    #: Answer latency, milliseconds. p50 and p95 only — a mean hides the tail.
    latency_p50_ms = models.PositiveIntegerField(default=0)
    latency_p95_ms = models.PositiveIntegerField(default=0)

    #: How many distinct scripts were answered that day, e.g. te-IN, hi-IN, en-IN.
    languages = models.JSONField(default=list, blank=True)

    class Meta:
        db_table = "ops_daily_stat"
        ordering = ("-day",)
        constraints = [
            models.UniqueConstraint(fields=["day", "provider", "model"],
                                    name="unique_stat_per_day_provider_model"),
        ]
        indexes = [models.Index(fields=["-day"])]

    @property
    def tokens_total(self) -> int:
        return self.tokens_in + self.tokens_out

    def __str__(self) -> str:
        return f"{self.day} {self.provider}/{self.model or '-'} {self.requests} req"


class Alert(models.Model):
    """One firing. Kept, because 'how often does this happen?' is the next question."""

    class Severity(models.TextChoices):
        WARNING = "warning", "Warning"
        CRITICAL = "critical", "Critical"

    rule = models.CharField(max_length=64, db_index=True)
    severity = models.CharField(max_length=10, choices=Severity.choices,
                                default=Severity.WARNING)
    title = models.CharField(max_length=200)
    detail = models.TextField(blank=True)
    #: The numbers behind it, so the message can be checked later.
    context = models.JSONField(default=dict, blank=True)

    fired_at = models.DateTimeField(auto_now_add=True, db_index=True)
    delivered = models.BooleanField(default=False)
    delivery_error = models.CharField(max_length=300, blank=True)
    acknowledged_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "ops_alert"
        ordering = ("-fired_at",)
        indexes = [models.Index(fields=["rule", "-fired_at"])]

    def __str__(self) -> str:
        return f"{self.severity}: {self.title}"


class BenchmarkRun(TimeStampedModel):
    """Immutable record of an evaluated benchmark trial.

    Separates:
    - evaluation_type: 'base_model' vs 'agent_system'
    - target_id: e.g. 'sarvam-105b', 'gpt-4o', 'salaar_multi_agent'
    - status_state: 'verified', 'preliminary', 'illustrative', 'not_measured'
    """

    class EvaluationType(models.TextChoices):
        BASE_MODEL = "base_model", "Base Model API"
        AGENT_SYSTEM = "agent_system", "Agent System"

    class StatusState(models.TextChoices):
        VERIFIED = "verified", "Verified"
        PRELIMINARY = "preliminary", "Preliminary"
        ILLUSTRATIVE = "illustrative", "Illustrative"
        NOT_MEASURED = "not_measured", "Not yet measured"
        STALE = "stale", "Stale"

    case_id = models.CharField(max_length=64, db_index=True)
    task_category = models.CharField(max_length=64, db_index=True)
    evaluation_type = models.CharField(
        max_length=32,
        choices=EvaluationType.choices,
        default=EvaluationType.BASE_MODEL,
        db_index=True,
    )
    target_id = models.CharField(max_length=64, db_index=True)
    provider = models.CharField(max_length=64)
    language = models.CharField(max_length=16, default="en-IN")
    status_state = models.CharField(
        max_length=32,
        choices=StatusState.choices,
        default=StatusState.PRELIMINARY,
        db_index=True,
    )
    success = models.BooleanField(default=True)
    scores = models.JSONField(default=dict, blank=True)
    metrics = models.JSONField(default=dict, blank=True)  # latency_ms, tokens_in, tokens_out, cost_inr
    prompt_snippet = models.CharField(max_length=250, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        db_table = "ops_benchmark_run"
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=["evaluation_type", "target_id"]),
            models.Index(fields=["task_category", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"[{self.evaluation_type}] {self.target_id} - {self.case_id} ({self.status_state})"

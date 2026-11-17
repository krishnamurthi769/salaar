"""Agent run bookkeeping and company memory.

The completion contract from the design is enforced by the schema: every run and
every step has a terminal status, so a planned step can never silently disappear.
"""
from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel
from apps.core.owned import OwnedManager

# A run is finished only when it is done, has definitively failed, or was cancelled.
# `retry` and `interrupted` are deliberately NOT terminal: they are resumable.
RUN_TERMINAL = ("done", "failed", "cancelled")
# A step is finished unless it is still running. `retry` means "needs another pass".
STEP_TERMINAL = ("done", "failed", "retry", "cancelled")


class RunStatus(models.TextChoices):
    RUNNING = "running", "Running"
    INTERRUPTED = "interrupted", "Interrupted"
    DONE = "done", "Done"
    FAILED = "failed", "Failed"
    RETRY = "retry", "Retry"
    AWAITING_HUMAN = "awaiting_human", "Awaiting human"
    CANCELLED = "cancelled", "Cancelled"


class AgentRun(TimeStampedModel):

    #: The tenant boundary. Every read filters on this — see apps/organisations.
    organization = models.ForeignKey(
        "organisations.Organization", on_delete=models.CASCADE,
        related_name="+", null=True, blank=True, db_index=True,
    )
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                              related_name="agent_runs", null=True, blank=True)
    message = models.ForeignKey("conversations.Message", on_delete=models.CASCADE,
                                related_name="runs", null=True, blank=True)
    status = models.CharField(max_length=16, choices=RunStatus.choices, default=RunStatus.RUNNING)
    goal = models.CharField(max_length=500, blank=True)
    plan = models.JSONField(default=list, blank=True,
                            help_text="Ordered steps, each with an explicit success criterion.")
    state = models.JSONField(default=dict, blank=True,
                             help_text="Last persisted graph state, for resuming after a restart.")
    iterations = models.PositiveIntegerField(default=0)
    cost_tokens = models.PositiveIntegerField(default=0)
    duration_ms = models.PositiveIntegerField(default=0)
    trace_id = models.CharField(max_length=64, blank=True, db_index=True)
    error = models.CharField(max_length=300, blank=True)
    #: The language the answer was written in, e.g. "te-IN". Recorded because "we answer in
    #: Indian languages" is a claim that should be countable, not asserted.
    language = models.CharField(max_length=12, blank=True, default="")

    #: DEF-001: endpoints read a run only through `objects.owned_by(user)`.
    objects = OwnedManager("owner")

    class Meta:
        db_table = "agents_run"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["status", "-created_at"])]

    @property
    def is_terminal(self) -> bool:
        """True only when the run needs no further work."""
        return self.status in RUN_TERMINAL

    def unfinished_steps(self):
        """Steps that are not in a terminal state — must be empty when a run ends."""
        return self.steps.exclude(status__in=STEP_TERMINAL)


class AgentStep(TimeStampedModel):
    run = models.ForeignKey(AgentRun, on_delete=models.CASCADE, related_name="steps")
    node = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=RunStatus.choices, default=RunStatus.RUNNING)
    attempt = models.PositiveIntegerField(default=0)
    input_digest = models.CharField(max_length=64, blank=True)
    output_digest = models.CharField(max_length=64, blank=True)
    tokens = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=300, blank=True)
    #: Which instructions produced this step, e.g. "analysis@v2". Without it, a change to
    #: how an agent thinks cannot be compared against the answers it gave before.
    prompt_version = models.CharField(max_length=64, blank=True)

    class Meta:
        db_table = "agents_step"
        ordering = ("created_at",)
        indexes = [models.Index(fields=["run", "created_at"])]
        constraints = [
            # One row per node per run, updated in place: that is what makes a
            # resumed run idempotent instead of duplicating completed work.
            models.UniqueConstraint(fields=["run", "node"], name="unique_step_per_node"),
        ]


class ToolCall(TimeStampedModel):
    run = models.ForeignKey(AgentRun, on_delete=models.CASCADE, related_name="tool_calls")
    step = models.ForeignKey(AgentStep, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="tool_calls")
    tool = models.CharField(max_length=64)
    args_digest = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=16, choices=RunStatus.choices, default=RunStatus.RUNNING)
    latency_ms = models.PositiveIntegerField(default=0)
    idem_key = models.CharField(max_length=128, blank=True, db_index=True)

    class Meta:
        db_table = "agents_tool_call"
        ordering = ("-created_at",)


class ActionApproval(TimeStampedModel):
    """Human-in-the-loop gate: created when a tool requires explicit human approval."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    run = models.ForeignKey(AgentRun, on_delete=models.CASCADE, related_name="approvals")
    step = models.ForeignKey(AgentStep, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="approvals")
    tool = models.CharField(max_length=64)
    action = models.CharField(max_length=255)
    arguments = models.JSONField(default=dict, blank=True)
    risk = models.CharField(max_length=32, default="prompt")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    decision_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="decided_approvals")
    decision_reason = models.CharField(max_length=300, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    #: DEF-001: endpoints read an approval only through `objects.owned_by(user)`.
    objects = OwnedManager("run__owner")

    class Meta:
        db_table = "agents_action_approval"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["status", "-created_at"])]

    def __str__(self) -> str:
        return f"Approval for {self.tool} on run {self.run_id} ({self.status})"


class MemoryEntry(TimeStampedModel):
    """Company memory, with an explicit kind and scope so policies can differ per kind.

    Separates:
      * Organization memory (shared across all org members)
      * User memory (private to user)
      * Agent memory (specific to a custom agent)
      * Conversation & Mission memory (ephemeral / scoped context)
    """

    class Kind(models.TextChoices):
        PROFILE = "profile", "Company profile"
        PREFERENCE = "preference", "Preference"
        CONSTRAINT = "constraint", "Constraint"
        EPISODE = "episode", "Past task"
        FACT = "fact", "Verified Fact"

    class Scope(models.TextChoices):
        ORGANIZATION = "organization", "Organization"
        USER = "user", "User"
        AGENT = "agent", "Agent"
        CONVERSATION = "conversation", "Conversation"
        MISSION = "mission", "Mission"

    organization = models.ForeignKey(
        "organisations.Organization", on_delete=models.CASCADE,
        related_name="memories", null=True, blank=True, db_index=True,
    )
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="memories", null=True, blank=True)
    scope = models.CharField(max_length=24, choices=Scope.choices, default=Scope.ORGANIZATION, db_index=True)
    target_id = models.CharField(max_length=64, blank=True, db_index=True)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    key = models.CharField(max_length=120)
    value = models.JSONField(default=dict, blank=True)
    source_run = models.ForeignKey(AgentRun, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name="memories")
    source_ref = models.CharField(max_length=255, blank=True)
    confidence = models.FloatField(default=1.0)
    expires_at = models.DateTimeField(null=True, blank=True)

    #: DEF-001: endpoints read a memory only through `objects.owned_by(user)`.
    objects = OwnedManager("user")

    class Meta:
        db_table = "agents_memory"
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=["organization", "scope", "-created_at"]),
            models.Index(fields=["user", "scope", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.scope}:{self.kind}:{self.key}"


# The agent entity lives in its own module to keep this one about runs and steps.
# Django only auto-discovers `models.py`, so the import is what registers it.
from apps.agents.models_agent import Agent  # noqa: E402,F401

"""The Agent — a named, persistent character that belongs to one account.

This is the entity everything else attaches to: rules, memory, skills and routines all
hang off an agent, which is why it comes first.

Tenancy is explicit. `owner` is required, and every read path filters on it in the query
— Open Dot runs on one person's laptop and can assume a single user; SALAAR cannot.
"""
from __future__ import annotations

from django.conf import settings
from django.db import models

from apps.agents.identity import Look
from apps.core.models import TimeStampedModel


class Agent(TimeStampedModel):
    class Status(models.TextChoices):
        IDLE = "idle", "Idle"
        WORKING = "working", "Working"
        WAITING = "waiting", "Waiting for you"
        PAUSED = "paused", "Paused"

    class Motif(models.TextChoices):
        ARCH = "arch", "Arch"
        BUTTERFLY = "butterfly", "Butterfly"
        PEACOCK = "peacock", "Peacock"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                              related_name="agents")
    name = models.CharField(max_length=80)
    role = models.CharField(max_length=80, blank=True)
    purpose = models.TextField(blank=True, help_text="What this agent is for, in one sentence.")
    instructions = models.TextField(blank=True, help_text="How you want it to work.")

    # The visual identity. Stored as data so the artwork stays swappable.
    motif = models.CharField(max_length=16, choices=Motif.choices, default=Motif.ARCH)
    look = models.JSONField(default=dict, blank=True)

    #: The built-in worker this agent maps to, if any. Empty means it is a
    #: coordinator or a verifier rather than a specialist.
    worker = models.CharField(max_length=32, blank=True)
    tools = models.JSONField(default=list, blank=True)

    # -- the blueprint's configuration contract (p4) -----------------------
    #
    # These are the fields that make an agent *governable* rather than merely describable.
    # Without them an agent has a name and a personality but no budget, no permission and
    # no way to say what it is not allowed to do.

    #: Which model answers, and how hard it should think. Empty means "the account default".
    model = models.CharField(max_length=64, blank=True,
                             help_text="Leave blank to use the account's default model.")
    reasoning_effort = models.CharField(
        max_length=10, blank=True,
        help_text="off, low, medium or high. Blank uses the account default.")
    max_tokens = models.PositiveIntegerField(
        default=0, help_text="Per answer. Zero means the account default.")

    #: What it may reach. A dict of explicit booleans, defaulting to nothing.
    permissions = models.JSONField(
        default=dict, blank=True,
        help_text="read_documents, external_write, financial_actions — all false unless set.")
    #: When a person must be asked. The blueprint calls this the approval policy.
    approval_policy = models.JSONField(
        default=dict, blank=True,
        help_text="required_for_external_actions, required_for_spend.")
    #: Whose context it may see: organization, person, or none.
    memory_scope = models.CharField(max_length=16, default="organization")

    #: Hard limits. A run that exceeds these stops rather than spending without bound.
    budget_tokens = models.PositiveIntegerField(default=0, help_text="Zero means no cap.")
    timeout_seconds = models.PositiveIntegerField(default=120)
    max_iterations = models.PositiveIntegerField(default=25)

    #: Increments whenever the instructions or configuration change, so a change can be
    #: seen, compared and undone rather than discovered later.
    version = models.PositiveIntegerField(default=1)

    status = models.CharField(max_length=12, choices=Status.choices, default=Status.IDLE)
    activity = models.CharField(max_length=120, blank=True,
                                help_text="What it is doing right now, e.g. 'Reading your sources'.")
    is_default = models.BooleanField(default=False,
                                     help_text="Seeded with the account rather than created by hand.")
    position = models.PositiveIntegerField(default=0, help_text="Order on the wall.")

    class Meta:
        db_table = "agents_agent"
        ordering = ("position", "created_at")
        constraints = [
            models.UniqueConstraint(fields=["owner", "name"], name="uniq_agent_name_per_owner"),
        ]
        indexes = [models.Index(fields=["owner", "status"])]

    def __str__(self) -> str:
        return f"{self.name} ({self.owner_id})"

    # -- the look ----------------------------------------------------------
    def get_look(self) -> Look:
        return Look.from_dict(self.look or {"motif": self.motif})

    def save(self, *args, **kwargs):
        # Keep `motif` and the look in step, so a filter on `motif` is always truthful.
        look = Look.from_dict({**(self.look or {}), "motif": self.motif})
        self.look = look.as_dict()
        self.motif = look.motif
        super().save(*args, **kwargs)

    def as_wall_entry(self) -> dict:
        """Everything the wall needs, and nothing it does not."""
        look = self.get_look()
        return {
            "id": str(self.id),
            "name": self.name,
            "role": self.role,
            "purpose": self.purpose,
            "status": self.status,
            "activity": self.activity,
            "motif": look.motif,
            "look": look.as_dict(),
            "tools": self.tools or [],
            "worker": self.worker,
            "is_default": self.is_default,
        }


class AgentVersion(models.Model):
    """A snapshot of an agent's configuration, taken whenever it changes.

    The blueprint asks for version history (p4). The reason is practical: an agent whose
    instructions were edited last Tuesday produces different work, and without a snapshot
    nobody can say what changed or put it back.
    """

    agent = models.ForeignKey("agents.Agent", on_delete=models.CASCADE,
                              related_name="versions")
    version = models.PositiveIntegerField()
    #: Everything that defines behaviour, captured together so a restore is exact.
    snapshot = models.JSONField(default=dict)
    note = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "agents_agent_version"
        ordering = ("-version",)
        constraints = [
            models.UniqueConstraint(fields=["agent", "version"], name="uniq_agent_version"),
        ]

    def __str__(self) -> str:
        return f"{self.agent_id} v{self.version}"


#: The fields a version snapshot captures — behaviour, not appearance.
SNAPSHOT_FIELDS = (
    "name", "role", "purpose", "instructions", "worker", "tools", "model",
    "reasoning_effort", "max_tokens", "permissions", "approval_policy", "memory_scope",
    "budget_tokens", "timeout_seconds", "max_iterations",
)


def snapshot(agent, *, note: str = "") -> AgentVersion:
    """Record the agent's current behaviour. Called on create and on every real change."""
    data = {field: getattr(agent, field) for field in SNAPSHOT_FIELDS}
    return AgentVersion.objects.create(agent=agent, version=agent.version,
                                       snapshot=data, note=note[:200])

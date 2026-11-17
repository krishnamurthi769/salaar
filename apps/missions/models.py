"""A mission: a business objective, worked, with a human deciding when it is done.

The blueprint's own Step 4 is the reason this exists:

    Founder Input → Mission → Planner → Agents → Quality Review → **Human Approval**
    → Business Blueprint

Every stage on that line already worked. The one that did not was approval — so a founder
got a finished document and no moment to say "no, that is not my business".

Three things define a mission, and all three are needed together:

1. **An objective** in the founder's words, not a form.
2. **A plan** — which specialists will work, and on what.
3. **An approval gate** — the draft exists, but it is not final until a person says so.

A mission with no deliverable is a to-do list. A deliverable with no mission is a form.
Neither is worth building alone.
"""
from __future__ import annotations

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.core.owned import OwnedManager
from apps.missions.evidence import EvidenceTier


class Mission(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PLANNING = "planning", "Planning"
        RUNNING = "running", "Running"
        #: The work is done and waiting for a person. Nothing is final in this state.
        AWAITING_APPROVAL = "awaiting_approval", "Waiting for you"
        COMPLETED = "completed", "Completed"
        REJECTED = "rejected", "Rejected"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                              related_name="missions")
    #: The tenant boundary. A mission is one business's work.
    organization = models.ForeignKey(
        "organisations.Organization", on_delete=models.CASCADE,
        related_name="+", null=True, blank=True, db_index=True,
    )

    title = models.CharField(max_length=200)
    #: What the founder actually said. Kept verbatim — a summary loses the intent.
    objective = models.TextField()
    #: What finishing looks like. Written before the work, so it can be judged against.
    success_criteria = models.TextField(blank=True)

    business_type = models.CharField(max_length=80, blank=True)
    location = models.CharField(max_length=120, blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    #: Which specialists will work, in order, and what each is for.
    plan = models.JSONField(default=list, blank=True)
    #: The draft produced by the agents, before approval. Markdown.
    draft = models.TextField(blank=True)
    #: The approved document. Only this is ever presented as finished.
    deliverable = models.TextField(blank=True)

    #: Who decided, and when. An approval with no name on it is not accountability.
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="approved_missions")
    approved_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True)

    language = models.CharField(max_length=12, default="en-IN")
    theme = models.CharField(max_length=24, default="boardroom")
    failure_reason = models.CharField(max_length=300, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    #: DEF-001: endpoints read a mission only through `objects.owned_by(user)`.
    objects = OwnedManager("owner")

    class Meta:
        db_table = "missions_mission"
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=["organization", "-created_at"]),
            models.Index(fields=["owner", "-created_at"]),
        ]

    def __str__(self) -> str:
        return self.title

    # -- state ------------------------------------------------------------
    @property
    def needs_approval(self) -> bool:
        return self.status == self.Status.AWAITING_APPROVAL

    @property
    def is_finished(self) -> bool:
        return self.status in {self.Status.COMPLETED, self.Status.REJECTED,
                               self.Status.FAILED}

    def can_approve(self, user) -> bool:
        """Only a member of the organisation may approve — and never a viewer.

        An approval is a person taking responsibility for a document. A viewer has no
        standing to take it.
        """
        if self.organization is None:
            return self.owner_id == getattr(user, "id", None)
        return self.organization.can_write(user)


class MissionEvent(models.Model):
    """What happened, in order. The audit trail an approval needs to be meaningful."""

    class Kind(models.TextChoices):
        CREATED = "created", "Created"
        PLANNED = "planned", "Planned"
        STEP = "step", "Step"
        DRAFTED = "drafted", "Draft ready"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        FAILED = "failed", "Failed"

    mission = models.ForeignKey(Mission, on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=16, choices=Kind.choices)
    #: A short line a person reads, e.g. "Finance finished the numbers".
    label = models.CharField(max_length=200, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "missions_event"
        ordering = ("created_at",)
        indexes = [models.Index(fields=["mission", "created_at"])]

    def __str__(self) -> str:
        return f"{self.mission_id}: {self.kind}"


def record(mission: Mission, kind: str, label: str = "", **detail) -> MissionEvent:
    return MissionEvent.objects.create(mission=mission, kind=kind, label=label[:200],
                                       detail=detail)


class PlanLineItem(models.Model):
    """A single line item in a business plan with mandatory evidence tier taxonomy."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    mission = models.ForeignKey(
        Mission,
        on_delete=models.CASCADE,
        related_name="line_items",
        null=True,
        blank=True,
        db_index=True,
    )
    name = models.CharField(max_length=200)
    category = models.CharField(max_length=120, blank=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    evidence_tier = models.CharField(
        max_length=20,
        choices=[(t.value, t.value.capitalize()) for t in EvidenceTier],
        default=EvidenceTier.ASSUMPTION.value,
    )
    source_name = models.CharField(max_length=255, null=True, blank=True)
    source_url = models.URLField(max_length=500, null=True, blank=True)
    as_of = models.DateField(null=True, blank=True)
    formula = models.CharField(max_length=255, null=True, blank=True)
    inputs = models.JSONField(default=list, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "missions_planlineitem"
        ordering = ("created_at",)

    def clean(self):
        super().clean()
        tier_val = (self.evidence_tier or "").lower()
        if tier_val == EvidenceTier.VERIFIED.value:
            errors = {}
            if not self.source_name or not str(self.source_name).strip():
                errors["source_name"] = "source_name is required when tier == verified"
            if not self.source_url or not str(self.source_url).strip():
                errors["source_url"] = "source_url is required when tier == verified"
            if not self.as_of:
                errors["as_of"] = "as_of is required when tier == verified"
            if errors:
                raise ValidationError(errors)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    @property
    def is_tainted_by_assumption(self) -> bool:
        if self.evidence_tier == EvidenceTier.ASSUMPTION.value:
            return True
        if self.evidence_tier == EvidenceTier.CALCULATED.value:
            for inp in self.inputs:
                if isinstance(inp, dict) and inp.get("tier") == EvidenceTier.ASSUMPTION.value:
                    return True
                elif isinstance(inp, str) and inp == EvidenceTier.ASSUMPTION.value:
                    return True
        return False

    @property
    def taint_status(self) -> str:
        if self.evidence_tier == EvidenceTier.CALCULATED.value:
            return "calculated from assumption" if self.is_tainted_by_assumption else "calculated from verified"
        return self.evidence_tier


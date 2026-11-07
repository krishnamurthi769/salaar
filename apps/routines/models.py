"""The Monday-morning check-in.

Salaar is a tool you ask things of. A partner also notices things — a document that changed,
a deadline that moved, a number that went the wrong way — without being asked.

The danger is obvious: an agent that speaks unprompted becomes a notification firehose, and
a founder stops reading it. So three rules, taken from how OpenDuet does it and adapted:

1. **Most runs say nothing.** A run reads only what is new since the last *successful* one.
   If nothing changed, nothing is recorded and nothing is said. Silence is the normal
   outcome, not a failure.
2. **It cannot act.** The initiator is `ROUTINE`, which caps privilege at read-only by
   construction — not by configuration, and not by asking the model nicely.
3. **It proposes; the person decides.** A finding is a card in the thread. The founder starts
   it or dismisses it. Nothing is sent, spent or changed.
"""
from __future__ import annotations

import logging

from django.db import models

logger = logging.getLogger("salaar.routines")


class Routine(models.Model):
    """One recurring check for one account. Disabled by default until the person opts in."""

    #: The tenant boundary. Every read filters on this — see apps/organisations.
    organization = models.ForeignKey(
        "organisations.Organization", on_delete=models.CASCADE,
        related_name="+", null=True, blank=True, db_index=True,
    )

    class Kind(models.TextChoices):
        #: The useful one: dates in the person's documents, plus the statutory calendar.
        DEADLINES = "deadlines", "Dates coming up"
        #: Kept for older rows. It only reported that a document had been added, which the
        #: person already knew, so it is no longer created by default.
        DOCUMENTS = "documents", "New or changed documents"

    owner = models.ForeignKey("accounts.User", on_delete=models.CASCADE,
                              related_name="routines")
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.DEADLINES)
    enabled = models.BooleanField(default=False)
    #: The watermark. Only work newer than this is looked at.
    last_run_at = models.DateTimeField(null=True, blank=True)
    last_success_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "routines_routine"
        constraints = [
            models.UniqueConstraint(fields=["owner", "kind"], name="unique_routine_per_kind"),
        ]

    def __str__(self) -> str:
        return f"{self.kind} routine for {self.owner_id}"


class Finding(models.Model):
    """Something worth telling the person about. One card, not a feed."""

    class Status(models.TextChoices):
        NEW = "new", "New"
        STARTED = "started", "Started"
        DISMISSED = "dismissed", "Dismissed"

    routine = models.ForeignKey(Routine, on_delete=models.CASCADE, related_name="findings")
    kind = models.CharField(max_length=30, default="documents")
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    #: What the card would start if the person taps it.
    suggestion = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.NEW)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "routines_finding"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["routine", "-created_at"])]

    def __str__(self) -> str:
        return self.title

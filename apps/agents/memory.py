"""Company memory.

Three kinds, three policies:
  * short-term  — the conversation itself (Conversation/Message); not duplicated here
  * long-term   — validated facts about the company (profile, preference, constraint)
  * episodic    — a compact record of a past task

The rule from the design is enforced in `should_persist`: only facts the critic
approved, of an allowed kind, are written. A conversation is not memory.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone

from apps.agents.models import MemoryEntry

logger = logging.getLogger("salaar.memory")

PERSISTABLE_KINDS = (
    MemoryEntry.Kind.PROFILE,
    MemoryEntry.Kind.PREFERENCE,
    MemoryEntry.Kind.CONSTRAINT,
    MemoryEntry.Kind.FACT,
)

EPISODE_TTL_DAYS = 180


@dataclass
class Fact:
    kind: str
    key: str
    value: dict
    scope: str = MemoryEntry.Scope.ORGANIZATION
    target_id: str = ""
    confidence: float = 1.0
    source_ref: str = ""


def should_persist(fact: Fact, *, validated: bool) -> bool:
    """Only validated, allowed-kind facts become long-term memory."""
    if not validated:
        return False
    if fact.kind not in PERSISTABLE_KINDS:
        return False
    if not fact.key or not fact.value:
        return False
    return True


def remember(
    user,
    fact: Fact,
    *,
    validated: bool = True,
    organization=None,
    scope: str | None = None,
    target_id: str = "",
    source_run=None,
    ttl_days: int | None = None,
) -> MemoryEntry | None:
    if not should_persist(fact, validated=validated):
        logger.info("memory skipped", extra={"event": "memory_skip", "kind": fact.kind})
        return None

    if organization is None and user is not None:
        try:
            from apps.organisations.models import default_organization_for
            organization = default_organization_for(user)
        except Exception:
            organization = None

    scope_val = scope or fact.scope or MemoryEntry.Scope.ORGANIZATION
    target_val = target_id or fact.target_id
    expires = timezone.now() + timedelta(days=ttl_days) if ttl_days else None

    # Update or create scoped memory
    filters = {
        "kind": fact.kind,
        "key": fact.key,
        "scope": scope_val,
        "target_id": target_val,
    }
    if scope_val == MemoryEntry.Scope.USER:
        filters["user"] = user
    elif organization:
        filters["organization"] = organization

    entry = MemoryEntry.objects.filter(**filters).first()
    if entry is None:
        entry = MemoryEntry.objects.create(
            user=user,
            organization=organization,
            scope=scope_val,
            target_id=target_val,
            kind=fact.kind,
            key=fact.key,
            value=fact.value,
            source_run=source_run,
            source_ref=fact.source_ref,
            confidence=fact.confidence,
            expires_at=expires,
        )
    else:
        entry.value = fact.value
        entry.source_run = source_run or entry.source_run
        entry.source_ref = fact.source_ref or entry.source_ref
        entry.confidence = fact.confidence
        if expires:
            entry.expires_at = expires
        entry.save()

    logger.info("memory written", extra={"event": "memory_write", "kind": fact.kind, "scope": scope_val})
    return entry


def remember_episode(user, *, run_id: str, summary: str, source_run=None, organization=None) -> MemoryEntry:
    if organization is None and user is not None:
        try:
            from apps.organisations.models import default_organization_for
            organization = default_organization_for(user)
        except Exception:
            organization = None

    return MemoryEntry.objects.update_or_create(
        user=user, kind=MemoryEntry.Kind.EPISODE, key=f"run:{run_id}",
        defaults={
            "organization": organization,
            "scope": MemoryEntry.Scope.MISSION if "mission" in run_id else MemoryEntry.Scope.ORGANIZATION,
            "value": {"summary": summary},
            "source_run": source_run,
            "expires_at": timezone.now() + timedelta(days=EPISODE_TTL_DAYS),
        },
    )[0]


def recall(
    user=None,
    *,
    organization=None,
    scope: str | None = None,
    target_id: str = "",
    limit: int = 20,
    query: str = "",
) -> list[dict]:
    """Scoped recall: long-term facts, newest first, expired entries excluded.

    Strictly honors tenant boundaries.
    """
    now = timezone.now()
    qs = MemoryEntry.objects.exclude(expires_at__lt=now)

    if organization is not None:
        # Organization scope: shared org memories
        if scope:
            if scope == MemoryEntry.Scope.USER:
                qs = qs.filter(organization=organization, scope=scope, user=user)
            else:
                qs = qs.filter(organization=organization, scope=scope)
        else:
            from django.db.models import Q
            if user:
                qs = qs.filter(
                    Q(organization=organization, scope=MemoryEntry.Scope.ORGANIZATION)
                    | Q(user=user, scope=MemoryEntry.Scope.USER)
                )
            else:
                qs = qs.filter(organization=organization, scope=MemoryEntry.Scope.ORGANIZATION)
    elif user is not None:
        if scope:
            qs = qs.filter(user=user, scope=scope)
        else:
            qs = qs.filter(user=user)
    else:
        return []

    if target_id:
        qs = qs.filter(target_id=target_id)

    qs = qs.filter(kind__in=PERSISTABLE_KINDS)

    if query:
        from django.db.models import Q
        q_lower = query.lower()
        qs = qs.filter(Q(key__icontains=q_lower) | Q(kind__icontains=q_lower))

    entries = list(qs.order_by("-confidence", "-created_at")[:limit])
    return [
        {
            "id": str(e.id),
            "kind": e.kind,
            "scope": e.scope,
            "target_id": e.target_id,
            "key": e.key,
            "value": e.value,
            "confidence": e.confidence,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in entries
    ]


def purge_expired() -> int:
    """Purge expired memory entries."""
    deleted, _ = MemoryEntry.objects.filter(expires_at__lt=timezone.now()).delete()
    return deleted


def facts_from_intent(intent) -> list[Fact]:
    """Derive persistable facts from a structured intent. Nothing is inferred."""
    facts: list[Fact] = []
    if intent.location:
        facts.append(Fact(kind=MemoryEntry.Kind.PROFILE, key="location",
                          value={"city": intent.location}))
    if intent.budget_inr:
        facts.append(Fact(kind=MemoryEntry.Kind.CONSTRAINT, key="budget",
                          value={"budget_inr": intent.budget_inr}))
    if intent.horizon_days:
        facts.append(Fact(kind=MemoryEntry.Kind.PREFERENCE, key="horizon",
                          value={"horizon_days": intent.horizon_days}))
    return facts

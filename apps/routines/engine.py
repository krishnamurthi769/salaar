"""What a check-in looks at, and when it stays quiet.

Deliberately small. It reads the documents that changed since the last successful run and
decides whether that is worth a card. Everything it produces is a *suggestion* — the run
holds no privilege to act, because its initiator is ROUTINE and that caps it at read-only.

The important behaviour is the empty one: no new documents means no finding, no message, and
the watermark still moves forward so the next run does not re-read the same silence.
"""
from __future__ import annotations

import logging

from django.utils import timezone

from apps.routines.models import Finding, Routine

logger = logging.getLogger("salaar.routines")

#: A run that would produce more than this is not a check-in, it is a dump.
MAX_FINDINGS = 3


def check_documents(routine: Routine) -> list[Finding]:
    """New or changed documents since the last successful run."""
    from apps.knowledge.models import Document

    since = routine.last_success_at
    query = Document.objects.filter(owner=routine.owner, status=Document.Status.INDEXED)
    if since is not None:
        query = query.filter(created_at__gt=since)
    fresh = list(query.order_by("-created_at")[: MAX_FINDINGS + 1])

    if not fresh:
        # The normal outcome. Nothing to say.
        return []

    findings = []
    for document in fresh[:MAX_FINDINGS]:
        findings.append(Finding.objects.create(
            routine=routine,
            kind="documents",
            title=f"New document: {document.title}"[:200],
            body=(
                f"“{document.title}” was added and indexed. I have not read it yet — "
                f"ask me about it and the answer will cite it."
            ),
            suggestion=f"Summarise {document.title} and tell me what matters for my business.",
        ))
    return findings


def check_deadlines(routine) -> list:
    """Dates worth a card, from the person's documents and the statutory calendar.

    **A deadline is reported once.** Without that the check-in speaks every week, because
    there is always a TDS date or a GST date within a month — and a thing that always speaks
    is a thing nobody reads. Once a card has been shown (or dismissed), the same deadline
    never produces another one.
    """
    from apps.routines.deadlines import check_deadlines as find

    already = set(routine.findings.values_list("title", flat=True))
    findings = []
    for deadline in find(routine):
        title = deadline.title[:200]
        if title in already:
            continue
        already.add(title)
        findings.append(Finding.objects.create(
            routine=routine, kind=deadline.kind,
            title=title, body=deadline.body[:1000],
            suggestion=deadline.suggestion[:500],
        ))
    return findings


CHECKS = {
    # the useful one
    "deadlines": check_deadlines,
    # kept so an older row still runs rather than silently doing nothing
    "documents": check_documents,
}


def run(routine: Routine) -> dict:
    """One check-in. Returns what happened, which is usually nothing."""
    if not routine.enabled:
        return {"ran": False, "reason": "disabled", "findings": 0}

    routine.last_run_at = timezone.now()
    routine.save(update_fields=["last_run_at", "updated_at"])

    check = CHECKS.get(routine.kind)
    if check is None:
        return {"ran": False, "reason": f"no check for {routine.kind}", "findings": 0}

    findings = check(routine)

    # The watermark only moves on success, so a failed run retries the same window rather
    # than silently skipping whatever it could not read.
    routine.last_success_at = timezone.now()
    routine.save(update_fields=["last_success_at", "updated_at"])

    logger.info("check-in", extra={
        "event": "routine_ran", "routine_id": str(routine.id), "kind": routine.kind,
        "findings": len(findings),
    })
    return {"ran": True, "findings": len(findings)}

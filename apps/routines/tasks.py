"""The scheduled half."""
from __future__ import annotations

import logging

from celery import shared_task

logger = logging.getLogger("salaar.routines")


@shared_task(name="routines.run_check_ins")
def run_check_ins() -> dict:
    """Every enabled routine, once. Scheduled by Celery beat.

    A routine runs as `ROUTINE`, which the policy caps at read-only by construction — so
    even a compromised or badly configured routine cannot send, spend or delete.
    """
    from apps.routines.engine import run
    from apps.routines.models import Routine

    ran = findings = 0
    for routine in Routine.objects.filter(enabled=True).select_related("owner"):
        try:
            result = run(routine)
        except Exception:  # noqa: BLE001 - one bad routine must not stop the others
            logger.exception("routine failed", extra={"routine_id": str(routine.id)})
            continue
        if result["ran"]:
            ran += 1
            findings += result["findings"]

    logger.info("check-ins complete", extra={
        "event": "routines_complete", "ran": ran, "findings": findings})
    return {"ran": ran, "findings": findings}

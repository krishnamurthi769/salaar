"""Scheduled rollups."""
from __future__ import annotations

import logging

from celery import shared_task

logger = logging.getLogger("salaar.ops")


@shared_task(name="ops.rollup_usage")
def rollup_usage(days: int = 1) -> dict:
    """Fold yesterday's runs into the daily stat table.

    Runs nightly. A day with no traffic writes no row, because a row of zeroes looks like
    data and is not.
    """
    from apps.ops.usage import rollup

    written = sum(len(rollup()) for _ in range(max(1, days)))
    logger.info("usage rollup", extra={"event": "usage_rollup_task", "rows": written})
    return {"rows": written}


@shared_task(name="ops.check_alerts")
def check_alerts() -> dict:
    """Run the alerting rules. Scheduled every minute by Celery beat.

    Every minute, not every five: a five-minute outage is five minutes of a customer
    losing confidence. The cooldown in each rule is what stops this becoming noise.
    """
    from apps.ops.alerts import evaluate

    fired = evaluate()
    return {"fired": len(fired), "rules": [a.rule for a in fired]}

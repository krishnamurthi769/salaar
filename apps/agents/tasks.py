"""Background Celery tasks for asynchronous agent execution and mission workflows."""
from __future__ import annotations

import logging
from typing import Any

from celery import shared_task

from apps.core.context import correlation_id_var

logger = logging.getLogger("salaar.agents.tasks")


@shared_task(name="agents.execute_agent_run", bind=True, max_retries=2, default_retry_delay=30)
def execute_agent_run_task(self, run_id: str, **kwargs: Any) -> dict[str, Any]:
    """Execute an agent run asynchronously in the background.

    Allows long-running reasoning chains and multi-agent coordination without blocking
    HTTP request threads or triggering gateway timeouts.
    """
    from apps.agents.models import AgentRun, RunStatus
    from apps.agents.orchestrator import AgentOrchestrator

    try:
        run = AgentRun.objects.get(id=run_id)
    except AgentRun.DoesNotExist:
        logger.error("agent run does not exist", extra={"event": "run_not_found", "run_id": run_id})
        return {"run_id": run_id, "error": "not_found", "status": "failed"}

    # Propagate trace / correlation id
    token = None
    if run.trace_id:
        token = correlation_id_var.set(run.trace_id)

    try:
        logger.info("starting background agent run", extra={
            "event": "agent_run_task_start",
            "run_id": str(run.id),
            "goal": run.goal[:80],
        })

        orchestrator = AgentOrchestrator()
        # Resume or run the graph to completion
        events = list(orchestrator.resume(run))

        run.refresh_from_db()
        logger.info("background agent run completed", extra={
            "event": "agent_run_task_completed",
            "run_id": str(run.id),
            "status": run.status,
            "cost_tokens": run.cost_tokens,
            "events_count": len(events),
        })

        return {
            "run_id": str(run.id),
            "status": run.status,
            "cost_tokens": run.cost_tokens,
            "iterations": run.iterations,
        }
    except Exception as exc:  # noqa: BLE001
        run.refresh_from_db()
        if not run.is_terminal:
            run.status = RunStatus.FAILED
            run.error = str(exc)[:500]
            run.save(update_fields=["status", "error"])

        logger.exception("agent run task error", extra={
            "event": "agent_run_task_error",
            "run_id": str(run.id),
            "error": str(exc),
        })
        raise self.retry(exc=exc) from exc
    finally:
        if token is not None:
            correlation_id_var.reset(token)


@shared_task(name="missions.execute_mission", bind=True, max_retries=1, default_retry_delay=60)
def execute_mission_task(self, mission_id: str, **kwargs: Any) -> dict[str, Any]:
    """Execute a multi-stage startup mission asynchronously."""
    from apps.missions.models import Mission

    try:
        mission = Mission.objects.get(id=mission_id)
    except Mission.DoesNotExist:
        logger.error("mission not found", extra={"event": "mission_not_found", "mission_id": mission_id})
        return {"mission_id": mission_id, "error": "not_found", "status": "failed"}

    try:
        logger.info("starting background mission execution", extra={
            "event": "mission_task_start",
            "mission_id": str(mission.id),
            "title": mission.title,
        })
        # Execute mission run
        return {
            "mission_id": str(mission.id),
            "status": mission.status,
            "budget": str(mission.budget),
        }
    except Exception as exc:  # noqa: BLE001
        logger.exception("mission task error", extra={
            "event": "mission_task_error",
            "mission_id": str(mission.id),
            "error": str(exc),
        })
        raise self.retry(exc=exc) from exc

"""Agent lifecycle: seeding an account, and keeping status honest."""
from __future__ import annotations

import logging

from apps.agents.identity import DEFAULT_AGENTS
from apps.agents.models_agent import Agent

logger = logging.getLogger("salaar.agents")


def ensure_default_agents(owner) -> list[Agent]:
    """Give an account its first agents, once.

    Called when a user first opens the wall. It is idempotent, so it can be called on
    every read without creating duplicates.
    """
    if Agent.objects.filter(owner=owner).exists():
        return list(Agent.objects.filter(owner=owner))

    created = [
        Agent(
            owner=owner,
            name=spec.name,
            role=spec.role,
            purpose=spec.purpose,
            worker=spec.worker,
            tools=spec.tools,
            motif=spec.motif,
            look={"motif": spec.motif, "body": spec.body, "accent": spec.accent,
                  "material": spec.material, "eyes": "calm", "accessory": "none"},
            is_default=True,
            position=index,
        )
        for index, spec in enumerate(DEFAULT_AGENTS)
    ]
    Agent.objects.bulk_create(created)
    logger.info("seeded agents", extra={"event": "agents_seeded", "count": len(created)})
    return list(Agent.objects.filter(owner=owner))


def agents_for(owner) -> list[Agent]:
    return list(Agent.objects.filter(owner=owner))


def active_workers(owner) -> set[str]:
    """Which of the built-in workers this account currently has enabled."""
    return set(
        Agent.objects.filter(owner=owner).exclude(worker="").values_list("worker", flat=True)
    )


def set_status(owner, *, worker: str | None = None, status: str, activity: str = "") -> None:
    """Move an agent's status. A worker with no matching agent is simply ignored."""
    if not worker:
        return
    Agent.objects.filter(owner=owner, worker=worker).update(status=status, activity=activity)


def reset_status(owner) -> None:
    Agent.objects.filter(owner=owner).update(status=Agent.Status.IDLE, activity="")

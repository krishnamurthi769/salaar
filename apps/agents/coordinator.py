"""The coordinator: turn a plan into a task graph with explicit success criteria."""
from __future__ import annotations

from dataclasses import dataclass, field

from apps.agents.workers import WORKERS


@dataclass
class TaskGraph:
    workers: list[str] = field(default_factory=list)
    success_criteria: list[str] = field(default_factory=list)


def build_task_graph(*, agents: list[str], deliverables: list[str],
                     available_workers: list[str] | None = None) -> TaskGraph:
    """One worker per planned capability, plus the criteria the critic will apply."""
    if available_workers is not None:
        valid = set(available_workers) | set(WORKERS.keys())
        workers = [name for name in agents if name in valid]
    else:
        workers = [name for name in agents if name in WORKERS] or [name for name in agents if name]
    if not workers:
        workers = ["retrieval"]

    criteria = [
        "every worker returns a result with status 'completed'",
        "every worker's summary is non-empty",
        "findings cite the supplied company sources where sources exist",
    ]
    if "cost_model" in deliverables:
        criteria.append("the cost reasoning stays inside the stated budget")
    if "ninety_day_plan" in deliverables:
        criteria.append("the plan is sequenced into milestones")

    return TaskGraph(workers=workers, success_criteria=criteria)

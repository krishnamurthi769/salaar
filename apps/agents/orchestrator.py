"""The public entry point for a multi-agent run."""
from __future__ import annotations

import logging
import time
from collections.abc import Iterator

from django.conf import settings

from apps.agents import memory as memory_module
from apps.agents.models import AgentRun, RunStatus
from apps.agents.runtime import RunContext, run_graph
from apps.agents.runtime import resume as resume_run
from apps.agents.workers import resolve_workers, tool_events
from apps.llm.router import ModelRouter

logger = logging.getLogger("salaar.agents")


class AgentOrchestrator:
    def __init__(self, *, router: ModelRouter | None = None, **options) -> None:
        self.router = router or ModelRouter()
        self.options = options

    def build_context(self, *, run: AgentRun, **overrides) -> RunContext:
        options = {**self.options, **overrides}
        return RunContext(
            run=run,
            router=self.router,
            worker_max_tokens=options.get("worker_max_tokens", settings.AGENTS_WORKER_MAX_TOKENS),
            worker_reasoning_effort=options.get(
                "worker_reasoning_effort", settings.AGENTS_WORKER_REASONING_EFFORT),
            token_budget=options.get("token_budget", settings.AGENTS_TOKEN_BUDGET),
            max_rework=options.get("max_rework", settings.AGENTS_MAX_REWORK),
            max_iterations=options.get("max_iterations", settings.AGENTS_MAX_ITERATIONS),
            crash_on=options.get("crash_on"),
            worker_overrides=options.get("worker_overrides"),
            max_concurrency=options.get("max_concurrency", settings.AGENTS_MAX_CONCURRENCY),
            max_tool_calls=options.get("max_tool_calls", settings.AGENTS_MAX_TOOL_CALLS),
        )

    def run(
        self,
        *,
        owner,
        goal: str,
        workers: list[str],
        deliverables: list[str],
        evidence: list | None = None,
        correlation_id: str | None = None,
        message=None,
        language: str = "",
        **overrides,
    ) -> Iterator[tuple[str, dict]]:
        started = time.monotonic()
        evidence_payload = [
            {
                "title": item.title, "source": item.source, "source_ref": item.source_ref,
                "as_of": item.source_date.date().isoformat() if item.source_date else None,
                "text": item.text,
            }
            for item in (evidence or [])
        ]

        org = getattr(message, "conversation", None)
        org = getattr(org, "organization", None) if org else None
        if org is None:
            from apps.organisations.models import default_organization_for

            org = default_organization_for(owner)

        run = AgentRun.objects.create(
            owner=owner,
            organization=org,
            message=message,
            goal=goal[:500],
            status=RunStatus.RUNNING,
            trace_id=correlation_id or "",
            plan=[{"node": name} for name in workers],
            # Countable, not asserted: "we answer in Indian languages" is a claim the usage
            # page should be able to prove.
            language=language or "",
        )
        yield ("run", {"run_id": str(run.id), "workers": workers})

        worker_specs = resolve_workers(workers, owner=owner)
        ctx = self.build_context(run=run, **overrides)
        state = {
            "run_id": str(run.id),
            "goal": goal,
            "correlation_id": correlation_id or "",
            "workers": workers,
            "deliverables": deliverables,
            "evidence": evidence_payload,
            "memory": memory_module.recall(owner),
            "worker_results": {},
            "steps": {},
            "attempts": {},
            "rework": 0,
            "tokens_used": 0,
            "status": RunStatus.RUNNING,
            "pending_tools": overrides.get("pending_tools", []),
        }

        final_state = state
        try:
            for node, status, snapshot in run_graph(ctx, state, worker_specs=worker_specs):
                state = final_state = snapshot
                yield ("step", {"node": node, "status": status,
                                "tokens": int(snapshot.get("tokens_used", 0)),
                                # Only the tools this worker actually ran, as a safe summary,
                                # so the panel shows real execution rather than a static list.
                                "tools": tool_events((snapshot.get("worker_results") or {}).get(node))})
                if status in (RunStatus.AWAITING_HUMAN, RunStatus.AWAITING_HUMAN.value, "awaiting_human"):
                    yield ("approval_required", {
                        "node": node,
                        "approval_id": (snapshot.get("pending_approval") or {}).get("id"),
                        "tool": (snapshot.get("pending_approval") or {}).get("tool"),
                        "reason": (snapshot.get("pending_approval") or {}).get("reason"),
                    })
                elif status in (RunStatus.CANCELLED, RunStatus.CANCELLED.value, "cancelled"):
                    yield ("cancelled", {"run_id": str(run.id)})
        except Exception as exc:  # noqa: BLE001 - a crash is a recorded failure, not a lost run
            run.refresh_from_db()
            # Interrupted, not failed: the checkpoint is intact and the run is
            # resumable, so marking it terminal would strand it.
            run.status = RunStatus.INTERRUPTED
            run.error = f"run crashed: {exc}"[:300]
            run.save(update_fields=["status", "error", "updated_at"])
            logger.warning("run crashed", extra={"event": "run_crashed"})
            yield ("step", {"node": "run", "status": "failed", "error": str(exc)})
            return

        run.refresh_from_db()
        if run.status == RunStatus.CANCELLED:
            yield ("result", {"run_id": str(run.id), "status": run.status, "error": run.error or "Cancelled by user"})
            return

        # Belt and braces: nothing may be left unfinished when a run ends.
        unfinished = list(run.unfinished_steps().values_list("node", flat=True))
        if unfinished and run.status == RunStatus.DONE:
            run.status = RunStatus.FAILED
            run.error = f"unfinished steps: {', '.join(unfinished)}"[:300]
            run.save(update_fields=["status", "error", "updated_at"])

        run.duration_ms = int((time.monotonic() - started) * 1000)
        run.save(update_fields=["duration_ms", "updated_at"])

        if run.status == RunStatus.DONE:
            memory_module.remember_episode(
                owner, run_id=str(run.id),
                summary=(run.state or {}).get("result", {}).get("summary", "")[:500],
                source_run=run,
            )

        yield ("result", {
            "run_id": str(run.id),
            "status": run.status,
            "error": run.error,
            **((run.state or {}).get("result") or final_state.get("result") or {}),
        })

    def resume(self, run: AgentRun, **overrides) -> Iterator[tuple[str, dict]]:
        if run.status in (RunStatus.CANCELLED, RunStatus.CANCELLED.value, "cancelled"):
            yield ("result", {"run_id": str(run.id), "status": run.status, "error": run.error or "Run cancelled."})
            return
        plan_workers = [s.get("node") for s in run.plan if isinstance(s, dict) and s.get("node")] if run.plan else ["retrieval"]
        worker_specs = resolve_workers(plan_workers, owner=run.owner)
        ctx = self.build_context(run=run, **overrides)
        for node, status, snapshot in resume_run(run, ctx, worker_specs=worker_specs):
            yield ("step", {"node": node, "status": status,
                            "tokens": int(snapshot.get("tokens_used", 0))})
        run.refresh_from_db()
        yield ("result", {"run_id": str(run.id), "status": run.status, "error": run.error,
                          **((run.state or {}).get("result") or {})})

    def cancel(self, run: AgentRun) -> bool:
        """Cancel a running, interrupted, or waiting run."""
        if run.is_terminal:
            return False
        run.status = RunStatus.CANCELLED
        run.error = "Cancelled by user"
        run.save(update_fields=["status", "error", "updated_at"])
        run.steps.exclude(status__in=("done", "failed", "cancelled")).update(
            status=RunStatus.CANCELLED, error="Cancelled by user"
        )
        return True

    def replay(self, run: AgentRun, from_node: str | None = None, **overrides) -> Iterator[tuple[str, dict]]:
        """Replay a run safely from a named node (or all nodes) without duplicating committed side effects."""
        all_executed_steps = list(run.steps.order_by("created_at").values_list("node", flat=True))
        if from_node and from_node in all_executed_steps:
            idx = all_executed_steps.index(from_node)
            nodes_to_clear = set(all_executed_steps[idx:]) | {"critic", "finalize"}
        elif from_node:
            nodes_to_clear = {from_node, "critic", "finalize"}
        else:
            nodes_to_clear = set(all_executed_steps)

        run.steps.filter(node__in=nodes_to_clear).delete()

        run.status = RunStatus.RUNNING
        run.error = ""
        st = dict(run.state or {})
        st["steps"] = {s.node: s.status for s in run.steps.all()}
        wr = dict(st.get("worker_results") or {})
        for n in nodes_to_clear:
            wr.pop(n, None)
        st["worker_results"] = wr
        st.pop("critique", None)
        st["status"] = RunStatus.RUNNING.value
        st["error"] = ""
        run.state = st
        run.save(update_fields=["status", "error", "state", "updated_at"])

        yield from self.resume(run, **overrides)

"""The orchestration runtime.

LangGraph owns the transitions; this module owns the guarantees around them:

  * **Completion contract** — every node ends `done`, `failed` or `retry`, and the
    recorder writes that to the database. A node that raises is recorded as failed,
    never dropped.
  * **Durability** — the full graph state is checkpointed after every superstep, so a
    process that dies mid-run can be resumed.
  * **Idempotence** — re-entering a node whose step is already `done` is a no-op, so a
    resumed run never redoes completed work.
"""
from __future__ import annotations

import logging
import time

from langgraph.graph import END, START, StateGraph

from apps.agents import critic as critic_module
from apps.agents.coordinator import build_task_graph
from apps.agents.models import AgentRun, AgentStep, RunStatus
from apps.agents.state import AgentState
from apps.agents.tools import ToolApprovalRequired
from apps.agents.workers import WORKERS, WorkerSpec, run_worker

logger = logging.getLogger("salaar.agents")


class RunContext:
    """Everything a node needs, injected so tests can drive failures and budgets."""

    def __init__(
        self,
        *,
        run: AgentRun,
        router,
        worker_max_tokens: int,
        token_budget: int,
        worker_reasoning_effort: str | None = None,
        max_rework: int,
        max_iterations: int,
        crash_on: set[str] | None = None,
        worker_overrides: dict | None = None,
        max_concurrency: int = 1,
        max_tool_calls: int = 0,
    ) -> None:
        self.run = run
        self.router = router
        self.worker_max_tokens = worker_max_tokens
        self.worker_reasoning_effort = worker_reasoning_effort
        self.token_budget = token_budget
        self.max_rework = max_rework
        self.max_iterations = max_iterations
        self.crash_on = crash_on or set()
        self.worker_overrides = worker_overrides or {}
        self.max_concurrency = max_concurrency
        self.max_tool_calls = max_tool_calls

    # -- persistence -------------------------------------------------------
    def checkpoint(self, state: dict) -> None:
        self.run.state = state
        self.run.iterations = int(state.get("iterations", self.run.iterations))
        self.run.status = state.get("status", self.run.status)
        self.run.cost_tokens = int(state.get("tokens_used", 0))
        self.run.error = (state.get("error") or "")[:300]
        self.run.save(update_fields=["state", "iterations", "status", "cost_tokens", "error", "updated_at"])

    def record(self, node: str, *, status: str, tokens: int = 0, error: str = "",
               output_digest: str = "") -> AgentStep:
        step, created = AgentStep.objects.get_or_create(run=self.run, node=node)
        step.status = status
        step.tokens = tokens
        step.error = error[:300]
        if output_digest:
            step.output_digest = output_digest
        if not created:
            step.attempt += 1
        step.save()
        return step


def _already_done(state: dict, node: str) -> bool:
    return (state.get("steps") or {}).get(node) == "done"


def _maybe_crash(ctx: RunContext, node: str) -> None:
    """Test seam: raise at a named node to simulate a process dying mid-run."""
    if node in ctx.crash_on:
        raise RuntimeError(f"simulated crash in {node}")


def build_graph(ctx: RunContext, worker_order: list[str],
                worker_specs: dict[str, WorkerSpec] | None = None):
    """Assemble and compile the graph.

    Independent workers are planned together but executed **in order**, not
    concurrently. Two reasons, both deliberate: every node writes through a single
    database connection (Django connections are not thread-safe), and running them
    one at a time is what makes cost control predictable. The graph topology keeps
    the workers as distinct nodes, so raising `AGENTS_MAX_CONCURRENCY` is a change
    to the executor, not a rewrite of the workflow.
    """
    specs = {**WORKERS, **(worker_specs or {})}
    worker_order = [name for name in worker_order if name in specs] or [name for name in worker_order if name] or ["retrieval"]
    builder = StateGraph(AgentState)

    # -- context -----------------------------------------------------------
    def node_context(state: AgentState) -> dict:
        if _already_done(state, "context"):
            return {}
        _maybe_crash(ctx, "context")
        started = time.monotonic()
        run_obj = getattr(ctx, "run", None)
        owner = getattr(run_obj, "owner", None)
        mem = state.get("memory")
        if mem is None and owner is not None:
            from apps.agents import memory as memory_module

            mem = memory_module.recall(owner)
        ctx.record("context", status=RunStatus.DONE, output_digest=f"{len(mem or [])} memories")
        logger.info("node", extra={"event": "node", "node": "context",
                                   "duration_ms": round((time.monotonic() - started) * 1000, 2)})
        return {
            "current_stage": "context",
            "memory": mem or [],
            "steps": {"context": "done"},
        }

    builder.add_node("context", node_context)

    # -- intent ------------------------------------------------------------
    def node_intent(state: AgentState) -> dict:
        if _already_done(state, "intent"):
            return {}
        _maybe_crash(ctx, "intent")
        started = time.monotonic()
        goal = state.get("goal", "")
        intent_info = {
            "goal": goal,
            "deliverables": list(state.get("deliverables") or []),
            "domain": "business_operations",
        }
        ctx.record("intent", status=RunStatus.DONE, output_digest=f"{len(intent_info['deliverables'])} deliverables")
        logger.info("node", extra={"event": "node", "node": "intent",
                                   "duration_ms": round((time.monotonic() - started) * 1000, 2)})
        return {
            "current_stage": "intent",
            "intent_data": intent_info,
            "steps": {"intent": "done"},
        }

    builder.add_node("intent", node_intent)

    # -- plan --------------------------------------------------------------
    def node_plan(state: AgentState) -> dict:
        if _already_done(state, "plan"):
            return {}
        _maybe_crash(ctx, "plan")
        started = time.monotonic()
        graph = build_task_graph(
            agents=list(state.get("workers") or []),
            deliverables=list(state.get("deliverables") or []),
            available_workers=list(specs.keys()),
        )
        ctx.record("plan", status=RunStatus.DONE,
                   output_digest=f"{len(graph.workers)} workers")
        logger.info("node", extra={"event": "node", "node": "plan",
                                   "duration_ms": round((time.monotonic() - started) * 1000, 2)})
        return {
            "current_stage": "planning",
            "workers": graph.workers,
            "success_criteria": graph.success_criteria,
            "steps": {"plan": "done"},
        }

    builder.add_node("plan", node_plan)

    # -- agent_selection ---------------------------------------------------
    def node_agent_selection(state: AgentState) -> dict:
        if _already_done(state, "agent_selection"):
            return {}
        _maybe_crash(ctx, "agent_selection")
        started = time.monotonic()
        selected = [w for w in (state.get("workers") or []) if w in specs] or worker_order
        ctx.record("agent_selection", status=RunStatus.DONE, output_digest=f"{len(selected)} agents")
        logger.info("node", extra={"event": "node", "node": "agent_selection",
                                   "duration_ms": round((time.monotonic() - started) * 1000, 2)})
        return {
            "current_stage": "agent_selection",
            "workers": selected,
            "steps": {"agent_selection": "done"},
        }

    builder.add_node("agent_selection", node_agent_selection)

    # -- workers -----------------------------------------------------------
    def make_worker_node(name: str):
        def node(state: AgentState) -> dict:
            if _already_done(state, name):
                return {}
            _maybe_crash(ctx, name)
            spec = specs.get(name) or WORKERS.get(name) or WorkerSpec(
                name=name, role=name.title(), focus=f"Execute tasks for {name}.", instructions="Answer carefully."
            )
            started = time.monotonic()
            try:
                result = ctx.worker_overrides.get(name, run_worker)(spec, state, ctx) \
                    if name in ctx.worker_overrides else run_worker(spec, state, ctx)
                tokens = int(result.get("tokens", 0))
                ctx.record(name, status=RunStatus.DONE, tokens=tokens,
                           output_digest=result.get("status", "completed"))
                logger.info("node", extra={"event": "node", "node": name,
                                           "duration_ms": round((time.monotonic() - started) * 1000, 2)})
                return {
                    "worker_results": {name: result},
                    "steps": {name: "done"},
                    "tokens_used": int(state.get("tokens_used", 0)) + tokens,
                }
            except ToolApprovalRequired as exc:
                ctx.record(name, status=RunStatus.AWAITING_HUMAN, error=f"Approval required: {exc.message}")
                logger.info("node awaiting approval", extra={"event": "node_awaiting_approval", "node": name})
                return {
                    "worker_results": {name: {"agent": name, "status": "awaiting_human",
                                              "summary": f"Paused awaiting approval for {exc.tool}",
                                              "findings": [], "evidence": [],
                                              "risks": [exc.message]}},
                    "steps": {name: RunStatus.AWAITING_HUMAN.value},
                    "status": RunStatus.AWAITING_HUMAN.value,
                    "error": exc.message,
                    "pending_approval": {"id": exc.approval_id, "tool": exc.tool, "reason": exc.message},
                }
            except Exception as exc:  # noqa: BLE001 - every failure is recorded, never swallowed
                ctx.record(name, status=RunStatus.FAILED, error=str(exc))
                logger.warning("node failed", extra={"event": "node_failed", "node": name})
                return {
                    "worker_results": {name: {"agent": name, "status": "failed",
                                              "summary": "", "findings": [], "evidence": [],
                                              "risks": [str(exc)]}},
                    "steps": {name: "failed"},
                }

        return node

    registered_nodes = set()
    for name in specs:
        builder.add_node(name, make_worker_node(name))
        registered_nodes.add(name)
    for name in worker_order:
        if name not in registered_nodes:
            builder.add_node(name, make_worker_node(name))
            registered_nodes.add(name)

    # -- critic ------------------------------------------------------------
    def node_critic(state: AgentState) -> dict:
        if _already_done(state, "critic"):
            return {}
        if state.get("status") == RunStatus.AWAITING_HUMAN:
            return {}
        _maybe_crash(ctx, "critic")
        started = time.monotonic()
        verdict = critic_module.critique(state)

        rework_so_far = int(state.get("rework", 0))
        budget = int(state.get("max_rework", ctx.max_rework))
        wants_rework = bool(verdict.get("rework"))

        if verdict["passed"]:
            status = RunStatus.DONE
        elif wants_rework and rework_so_far <= budget:
            status = RunStatus.RETRY
        else:
            status = RunStatus.FAILED

        cleared_steps = {}
        if wants_rework and rework_so_far <= budget:
            rw = verdict.get("rework")
            targets = rw if isinstance(rw, (list, tuple, set)) else worker_order
            for w in targets:
                cleared_steps[w] = "retry"

        ctx.record("critic", status=status,
                   output_digest="passed" if verdict["passed"] else status.value)
        logger.info("node", extra={"event": "node", "node": "critic",
                                   "duration_ms": round((time.monotonic() - started) * 1000, 2)})
        return {
            "critique": verdict,
            # A critic that asked for rework must run again, so it is not marked done.
            "steps": {"critic": status.value, **cleared_steps},
            "rework": rework_so_far + (1 if wants_rework else 0),
        }

    builder.add_node("critic", node_critic)

    # -- finalize ----------------------------------------------------------
    def node_finalize(state: AgentState) -> dict:
        if _already_done(state, "finalize"):
            return {}
        _maybe_crash(ctx, "finalize")
        results = state.get("worker_results") or {}
        verdict = state.get("critique") or {"passed": False, "reasons": ["no critique ran"]}
        failed = [name for name, r in results.items() if r.get("status") not in ("completed", "awaiting_human")]
        awaiting = [name for name, r in results.items() if r.get("status") == "awaiting_human"]

        if state.get("status") in (RunStatus.CANCELLED, RunStatus.CANCELLED.value, "cancelled"):
            status = RunStatus.CANCELLED
            error = state.get("error") or "Cancelled by user"
        elif awaiting or state.get("status") in (RunStatus.AWAITING_HUMAN, RunStatus.AWAITING_HUMAN.value, "awaiting_human"):
            status = RunStatus.AWAITING_HUMAN
            error = state.get("error") or "Awaiting human approval to proceed."
        elif failed or not verdict.get("passed"):
            status = RunStatus.FAILED
            error = "; ".join(verdict.get("reasons") or [f"failed workers: {', '.join(failed)}"])
        else:
            status = RunStatus.DONE
            error = ""

        summary_parts = [
            f"{name}: {r.get('summary', '')}" for name, r in sorted(results.items())
            if r.get("summary")
        ]
        ctx.record("finalize", status=status, error=error)
        return {
            "current_stage": "completion",
            "steps": {"finalize": "done" if status != RunStatus.CANCELLED else "cancelled"},
            "status": status,
            "error": error,
            "result": {
                "status": status,
                "summary": "\n".join(summary_parts),
                "workers": sorted(results),
                "failed_workers": failed,
                "critique": verdict,
                "tokens_used": int(state.get("tokens_used", 0)),
            },
        }

    builder.add_node("finalize", node_finalize)

    # -- wiring ------------------------------------------------------------
    builder.add_edge(START, "context")
    builder.add_edge("context", "intent")
    builder.add_edge("intent", "plan")
    builder.add_edge("plan", "agent_selection")
    builder.add_edge("agent_selection", worker_order[0])
    for current, following in zip(worker_order, worker_order[1:], strict=False):
        builder.add_edge(current, following)
    builder.add_edge(worker_order[-1], "critic")

    def route_after_critic(state: AgentState) -> str:
        if state.get("status") in (RunStatus.AWAITING_HUMAN, RunStatus.CANCELLED, "awaiting_human", "cancelled"):
            return "finalize"
        verdict = state.get("critique") or {}
        if verdict.get("passed"):
            return "finalize"
        allowed = int(state.get("rework", 0)) <= int(state.get("max_rework", ctx.max_rework))
        if allowed:
            rw = verdict.get("rework")
            if isinstance(rw, (list, tuple, set)):
                for name in worker_order:
                    if name in rw:
                        return name
            elif rw:
                return worker_order[0]
        return "finalize"

    builder.add_conditional_edges("critic", route_after_critic, [*worker_order, "finalize"])
    builder.add_edge("finalize", END)

    return builder.compile()


def run_graph(ctx: RunContext, state: dict, worker_specs: dict[str, WorkerSpec] | None = None):
    """Stream the graph, checkpointing after every superstep. Yields (node, state)."""
    order = list(state.get("workers") or ["retrieval"])
    if worker_specs is not None:
        try:
            graph = build_graph(ctx, order, worker_specs=worker_specs)
        except TypeError:
            graph = build_graph(ctx, order)
    else:
        graph = build_graph(ctx, order)
    # max_concurrency=1 by default: the recorder writes to one database connection,
    # and SQLite (the test backend) refuses concurrent writers. The fan-out topology
    # is unchanged, so raising this once the checkpoint store is a pooled Postgres
    # connection is a configuration change, not a rewrite.
    config = {
        "recursion_limit": ctx.max_iterations,
        "max_concurrency": getattr(ctx, "max_concurrency", 1),
    }
    state = {**state, "max_rework": ctx.max_rework, "token_budget": ctx.token_budget}
    ctx.checkpoint(state)

    seen: set[str] = set()
    for snapshot in graph.stream(state, config, stream_mode="values"):
        run_obj = getattr(ctx, "run", None)
        if run_obj and hasattr(run_obj, "id"):
            from apps.agents.models import AgentRun

            db_status = AgentRun.objects.filter(id=run_obj.id).values_list("status", flat=True).first()
            if db_status == RunStatus.CANCELLED:
                ctx.checkpoint(snapshot)
                yield "run", RunStatus.CANCELLED.value, snapshot
                break

        ctx.checkpoint(snapshot)
        steps = snapshot.get("steps") or {}
        for node, status in steps.items():
            marker = f"{node}:{status}"
            if marker not in seen:
                seen.add(marker)
                yield node, status, snapshot
        if snapshot.get("status") in (RunStatus.AWAITING_HUMAN, RunStatus.AWAITING_HUMAN.value, "awaiting_human"):
            break
        if snapshot.get("status") in (RunStatus.CANCELLED, RunStatus.CANCELLED.value, "cancelled"):
            break
    return


def resume(run: AgentRun, ctx: RunContext, worker_specs: dict[str, WorkerSpec] | None = None):
    """Continue a run from its last checkpoint. Idempotent: completed nodes are skipped."""
    if run.is_terminal:
        logger.info("resume skipped", extra={"event": "resume_skipped", "status": run.status})
        return
    if run.status in (RunStatus.CANCELLED, RunStatus.CANCELLED.value, "cancelled"):
        logger.info("resume skipped", extra={"event": "resume_skipped", "status": run.status})
        return
    state = dict(run.state or {})
    state.setdefault("run_id", str(run.id))
    state.setdefault("goal", run.goal)
    # If resuming from awaiting_human, reset the pending step so it re-runs with approved tool action
    steps = dict(state.get("steps") or {})
    for node, st in list(steps.items()):
        if st == RunStatus.AWAITING_HUMAN.value:
            steps.pop(node, None)
    state["steps"] = steps
    if state.get("status") == RunStatus.AWAITING_HUMAN.value:
        state["status"] = RunStatus.RUNNING.value
    yield from run_graph(ctx, state, worker_specs=worker_specs)

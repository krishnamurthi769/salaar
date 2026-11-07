# Phase 4 — Agents

Phase 4 turns a single model call into a workforce: a coordinator plans, specialists do
bounded work, an independent critic checks it, and the whole run is durable enough to
survive a restart.

## What shipped

### The graph (`apps/agents/runtime.py`)
LangGraph owns the transitions. This module owns the guarantees around them:
- **Completion contract** — every node ends `done`, `failed` or `retry`, written to the
  database by the recorder. A node that raises is recorded as failed, never dropped.
- **Durability** — the full graph state is checkpointed after every superstep into
  `AgentRun.state`, so a process that dies mid-run can be resumed.
- **Idempotence** — re-entering a node whose step is already `done` is a no-op, so a resumed
  run never redoes completed work. `AgentStep` is unique per `(run, node)` and updated in
  place; a re-run bumps `attempt`.

### The workers (`workers.py`) and critic (`critic.py`)
Four specialists — retrieval (research), analysis (finance), strategy, marketing — each
receiving only its task, the evidence, and what is already known about the company. Every
result must satisfy `WORKER_SCHEMA`; prose instead of a result is a failure, not a partial
success. The critic checks the results against the plan's success criteria deterministically
where it can — a model reviewing a model is useful signal, but not proof — and returns the
exact workers that must redo their work, so the graph routes back to those nodes rather than
regenerating everything. Rework is bounded by `AGENTS_MAX_REWORK`.

### Memory (`memory.py`)
Three kinds with three policies: short-term is the conversation itself; long-term holds
validated facts (profile, preference, constraint); episodic records past tasks. Only facts
the critic approved, of an allowed kind, are written — a conversation is not memory.

### Runs over HTTP
`GET /v1/runs/{id}` returns the full trace (plan, steps, status, tokens); `POST
/v1/runs/{id}/resume` continues an interrupted run. Runs are scoped to their owner.

## Exit criterion
> Task completion ≥ 0.95; restarts resume; failures explicit.

- `test_task_completion_rate_meets_the_target` runs ten task shapes and asserts ≥ 0.95.
- `test_every_planned_step_ends_in_a_terminal_state` asserts no run finishes with an
  unfinished step.
- `test_a_crashed_run_resumes_without_redoing_completed_work` interrupts a run at the critic,
  resumes it, and asserts the completed worker's `attempt` counter is unchanged.
- `test_a_broken_worker_fails_explicitly_rather_than_dropping_its_step` proves a worker that
  raises produces a recorded `failed` step and a `failed` run with a reason.
- `test_agent_failure_is_reported_not_hidden` proves the chat stream surfaces it.

## Deliberate deviation: workers execute sequentially
The task graph expresses independent workers as separate nodes, but they run **in order**,
not concurrently (`AGENTS_MAX_CONCURRENCY=1`). Two reasons: every node writes through a single
database connection (Django connections are not thread-safe, and SQLite refuses concurrent
writers), and one-at-a-time execution makes cost control predictable. The topology is
unchanged, so raising concurrency once the checkpoint store is a pooled Postgres connection
is a configuration change rather than a rewrite.

## Deferred
| Deferred | Phase |
| --- | --- |
| Token metering ledger, subscriptions, Razorpay | 5 |
| Frontend: chat history, streaming UI, visuals, clarify chips | 6 |
| Output guardrail: grounding/faithfulness scoring, prompt-injection adversarial suite | 7 |

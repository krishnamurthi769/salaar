# Phase 2 — LLM core

Phase 2 wires the reasoning engine behind the Phase 1 foundation. It is the layer
that decides *whether* to spend money on a model, *which* model to use, and *what
the user sees while they wait*.

## What shipped

### `apps/llm` — the model layer
- **Provider abstraction** (`base.LLMProvider`) with four implementations: `fake`
  (deterministic, used by tests and keyless development), `openai`, `anthropic` and
  `sarvam` (OpenAI-compatible). Every provider counts its own outbound calls, which is
  what makes the "zero downstream calls" guarantee testable.
- **Routing** (`ModelRouter`) maps a capability tier (`fast` / `strong`) to a concrete
  provider + model and falls through an ordered preference list when a provider has no
  credentials, instead of failing the request.
- **Resilience**: typed errors, retry with exponential backoff (retryable errors only),
  and a per-provider circuit breaker with a half-open state.
- **Structured output** (`structured.py`): extract JSON from a model response and validate
  it against a JSON Schema subset, so machine-consumed steps are never free text.
- **Budget** (`budget.py`): a per-request token ceiling that caps generation and refuses
  a completion that would breach it. Full metering lands in Phase 5.

### `apps/guardrails` — the domain boundary
- **Scope classification** (`scope.py`): a deterministic rule layer is the hard floor —
  out-of-scope categories (live sports, entertainment, homework, live data, trivia) are
  refused regardless of what any prompt says. An optional model classifier can tighten the
  uncertain middle band.
- **PII and secret redaction** (`pii.py`): emails, Indian phone numbers, Aadhaar, PAN,
  cards (Luhn-checked), API keys, bearer tokens and `password:`/`secret:` assignments are
  replaced with typed placeholders before the prompt is assembled.
- **Injection screening** (`injection.py`): flags instruction-override, prompt-reveal,
  role-hijack and policy-bypass patterns. Input sanitisation alone cannot stop injection,
  so this is a signal, and retrieved content stays untrusted downstream.

### `apps/pipeline` — the request path
`guardrail → intent → planner → (retrieval/agents: Phases 3–4) → stream → usage`
- **Intent analysis** (`intent.py`): parses Indian money phrasing (`₹5 lakh`, `5,00,000`,
  `2 crore`, `50k`), horizons, cities and deliverables. It asks a clarifying question only
  when the answer genuinely depends on the missing detail (a city for a market read, a
  budget for a cost model) — never for a horizon, which is defaulted and stated.
- **Planner** (`planner.py`): intent → a plan that is *data* (mode, tier, retrieval flag,
  agents, tools, token cap), not a side effect.
- **Streaming** (`streaming.py`, `views.py`): `POST /v1/chat` returns server-sent events
  with a fixed contract — `plan`, `clarify`, `refusal`, `token`, `usage`, `done`, `error`.

## Exit criterion
> Out-of-scope refused with zero downstream calls; tokens stream.

Both halves are asserted:
- `apps/pipeline/tests/test_guardrail_shortcircuit.py` parametrises six out-of-scope prompts
  and asserts the first event is `refusal`, no `token` is emitted, and `provider.calls == 0`.
- `apps/pipeline/tests/test_pipeline_events.py` and `test_chat_api.py` assert tokens stream
  in order, reassemble to the full answer, and that `usage`/`done` follow.

## Deliberately deferred
| Deferred | Phase |
| --- | --- |
| Ingestion, pgvector, hybrid retrieval, rerank, freshness | 3 |
| LangGraph orchestrator, workers, critic, memory, durability | 4 |
| Token metering ledger, subscriptions, Razorpay | 5 |
| Output guardrail (grounding/citation checks) and the composer's visual payloads | 6–7 |

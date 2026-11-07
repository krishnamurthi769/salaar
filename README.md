# SALAAR — Phase 1: Foundations

SALAAR is a domain-bounded, multi-agent AI assistant platform (see `docs/PHASE0.md` for the approved design).
This repository is the **Phase 1 foundation**: repository structure, configuration, authentication,
the database schema, and the observability skeleton. No LLM, retrieval or agent logic is wired yet —
those land in Phases 2–4 behind the interfaces defined here.

## Phase 1 exit criteria
> A user can sign up, log in, and a traced no-op request flows end to end.

That is demonstrated by `tests/` — every criterion has a test.

## Quick start
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements/dev.txt
cp .env.example .env          # then edit DJANGO_SECRET_KEY
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Run the checks:
```bash
make check     # ruff + django check + pytest
```

## Phase status
- **Phase 1 — Foundations** (done): config, auth, schema, observability.
- **Phase 2 — LLM core** (done): provider abstraction, guardrail layer, intent analysis,
  routing and token streaming. See `docs/PHASE2.md`.
- **Phase 3 — RAG** (done): pgvector-backed ingestion and hybrid retrieval with citations
  and freshness labels. See `docs/PHASE3.md`.
- **Phase 4 — Agents** (done): a LangGraph orchestrator with specialist workers, a critic,
  company memory and durable, resumable runs. See `docs/PHASE4.md`.
- **Phase 5 — Product** (done): the token ledger, entitlements, subscriptions and Razorpay
  payments. See `docs/PHASE5.md`.
- **Phase 6 — Frontend** (done): conversation persistence with correct ordering, and the chat
  interface. See `docs/PHASE6.md`.
- **Phase 7 — Hardening** (done): the output guardrail, an adversarial injection suite, cost
  controls, metrics and the load/SLO gate. See `docs/PHASE7.md`.
- **Phase 8 — Deployment** (done): container, compose, Kubernetes manifests, observability
  config, CI/CD and the runbooks. See `docs/PHASE8.md` and `deploy/README.md`.
- **Phase 11 — Agent entity & the emblem wall** (this snapshot): agents as named,
  persistent characters with a visual identity, and the wall that shows them.
- **Phase 10 — The visible engine**: the agent roster, the engine status
  strip, chat attachments and the connector surface — plus a connector API. See
  `frontend/README.md`.
- **Phase 9 — Live sources**: the fetch layer, three source adapters,
  change detection with versioning, the shared ecosystem corpus, and the Celery schedule.
  This closes Decision D10 on the engineering side. See `docs/D10_LIVE_SOURCES.md`.

## Layout
```
config/            Django project (settings split by environment, urls, asgi/wsgi, celery)
apps/core/         Shared primitives: base models, correlation-id middleware, JSON logging,
                   error taxonomy, health/readiness endpoints
apps/accounts/     Custom user model, per-device sessions, JWT auth endpoints
apps/billing/      Plan, Subscription, TokenLedger, Payment  (models only in Phase 1)
apps/conversations/Conversation, Message
apps/agents/       AgentRun, AgentStep, ToolCall             (models only in Phase 1)
apps/knowledge/    Document, Chunk                            (vectors added in Phase 3)
apps/ops/          Evaluation, AuditLog
apps/llm/          Provider abstraction (Sarvam/OpenAI/Anthropic/fake), routing, budget,
                   retries, circuit breaker, structured output
apps/guardrails/   Scope classification, PII/secret redaction, injection screening
apps/pipeline/     Intent analysis, planner, SSE streaming, the chat endpoint
apps/knowledge/    Vector field, embeddings, chunking, ingestion, hybrid retrieval,
                   document API, retrieval evaluation
apps/agents/       LangGraph runtime, workers, critic, coordinator, company memory,
                   run inspection and resume
apps/billing/      Token ledger, entitlements, subscriptions, Razorpay checkout,
                   verified webhooks, usage API
frontend/          the chat interface (dependency-free static app, see its README)
apps/ops/          metrics, cost controls, answer evaluation, the load harness
tests/             Unit + integration tests
docs/              Phase 0 design + runbook
```

## The chat endpoint
```bash
curl -N -X POST http://localhost:8000/v1/chat \
  -H "Authorization: Bearer $ACCESS" -H "Content-Type: application/json" \
  -d '{"message":"Launch a food delivery startup in Hyderabad with a 5 lakh budget"}'
```
It streams server-sent events: `plan`, `token`, `usage`, `done` — or `refusal`
when the request is outside the domain, in which case no model is called at all.

## Documents and retrieval
```bash
# ingest
curl -X POST http://localhost:8000/v1/documents \
  -H "Authorization: Bearer $ACCESS" -H "Content-Type: application/json" \
  -d '{"title":"EV market","text":"Demand for EV servicing in Hyderabad is rising."}'

# inspect retrieval without generating
curl -X POST http://localhost:8000/v1/search \
  -H "Authorization: Bearer $ACCESS" -H "Content-Type: application/json" \
  -d '{"query":"EV servicing demand in Hyderabad"}'

# retrieval quality gate
python manage.py run_eval
```

## Agent runs
Every in-scope request with a company context runs a multi-agent workflow. The chat stream
reports it as `step` events, and the full trace is inspectable afterwards:
```bash
curl http://localhost:8000/v1/runs/$RUN_ID -H "Authorization: Bearer $ACCESS"
curl -X POST http://localhost:8000/v1/runs/$RUN_ID/resume -H "Authorization: Bearer $ACCESS"
```

## Tokens, plans and payments
```bash
curl http://localhost:8000/v1/billing/plans                      # public catalogue
curl -X POST http://localhost:8000/v1/billing/checkout \
  -H "Authorization: Bearer $ACCESS" -H "Content-Type: application/json" \
  -d '{"plan_code":"pro","idempotency_key":"<uuid>"}'
curl http://localhost:8000/v1/usage -H "Authorization: Bearer $ACCESS"
```
`POST /v1/webhooks/razorpay` verifies the signature over the raw body, dedupes by event id,
and applies payment, subscription and token grant in one transaction.

## Deploying
```bash
cp .env.example .env.prod          # fill it in
docker compose -f deploy/docker-compose.prod.yml up -d
docker compose -f deploy/docker-compose.prod.yml exec api python manage.py preflight
./deploy/scripts/smoke.sh http://localhost
```
`deploy/README.md` argues the platform choice; `docs/RUNBOOK.md` is what you read at 3am.

## Start here
```
.\start.bat     # first time: creates the venv, installs, writes .env, serves
.\run.bat       # every time after that: migrates, gates, starts both services
```
Use the `.bat` files — Windows blocks unsigned `.ps1` scripts, and a `.bat` is not subject
to that policy. macOS / Linux: `./start.sh` and `./run.sh`. Full walkthrough: **`START.md`**.

## Running the interface
```bash
python manage.py migrate && python manage.py runserver 0.0.0.0:8000   # API
cd frontend && python3 -m http.server 3000                            # UI
```
Set `window.SALAAR_CONFIG = { demo: true }` before `assets/config.js` to review the UI with
a scripted stream and no backend at all.

## Live sources
```bash
python manage.py sources --sync          # upsert from KNOWLEDGE_SOURCES
python manage.py sources                 # what is configured, and how it last behaved
python manage.py reingest_sources        # refresh now
python manage.py reingest_sources --list-stale
```
An unchanged feed costs one conditional request and writes nothing. A changed item becomes a
new version and the old one is superseded. **Nothing is configured by default** — see
`docs/D10_LIVE_SOURCES.md`.

## Getting real output
```bash
# 1. prove a provider actually works before trusting it
python manage.py check_provider                       # the configured default
python manage.py check_provider --provider sarvam --stream
# 2. point the app at it
#    .env:  LLM_DEFAULT_PROVIDER=sarvam   SARVAM_API_KEY=...   LLM_ALLOW_FAKE_FALLBACK=false
```
The engine strip says **placeholder** while no real provider key is configured. When it
disappears, answers are coming from a model.

The model per tier is configuration: `LLM_FAST_MODEL` / `LLM_STRONG_MODEL` set it for every
provider, and `SARVAM_STRONG_MODEL`, `OPENAI_FAST_MODEL` and friends override per provider.
**Verify the names against the provider's current docs** — a stale model name is a 404.

## The hardening gates
```bash
# security: Django's own deployment checks must be clean
DJANGO_SETTINGS_MODULE=config.settings.prod python manage.py check --deploy --fail-level WARNING
# answer quality: grounding and citation correctness
python manage.py shell -c "from apps.ops.answer_eval import run_evaluation; print(run_evaluation().as_dict())"
# service objectives
python manage.py loadtest --requests 240 --concurrency 8
# operations
curl http://localhost:8000/v1/metrics -H "Authorization: Bearer $STAFF_ACCESS"   # Prometheus text
```

## Design rules honoured here
- **No hardcoded secrets.** Everything comes from the environment; `.env.example` documents the keys.
- **One error shape** everywhere: `{code, message, retryable, trace_id}`.
- **One correlation id** threads every request, log line and response header.
- **Money and permissions live in PostgreSQL**, never in a vector store (Phase 3 rule, respected by the schema).
- **Scope is enforced in code.** An out-of-scope or injection-suspect request is refused
  before any model or retrieval call — a test asserts the provider's call counter is zero.
- **The model never receives raw secrets.** PII and credentials are redacted before the
  prompt is assembled.
- **Authorization is part of the retrieval query**, never a filter applied afterwards, and a
  test proves a second user retrieves nothing from the first user's documents.
- **Assigned work always terminates.** Every planned step ends `done`, `failed` or `retry`,
  and a run cannot finish with an unfinished step — a test proves a deliberately broken
  worker produces an explicit failure rather than a quietly thinner answer.
- **Money moves exactly once.** Checkout is keyed by an idempotency key and a replayed
  webhook is deduped by event id — a test redelivers the same event and asserts the user was
  credited once, not twice.
- **Every money-moving action is audited** with an actor, a target and a timestamp.
- **Card data is never stored.** The gateway vaults it; we keep only its identifiers.
- **A quantity must reconcile.** An answer that asserts a number appearing nowhere in the
  evidence is flagged unsupported, however well its wording matches.
- **A stale version is never served.** Only `status = indexed` is searchable, so a
  superseded or failed document cannot come back as evidence.
- **The ecosystem corpus is shared deliberately, and only by the system.** A user's upload
  is private to them; a source refresh may write a shared document. The upload path cannot.
- **A document that gives orders is not evidence.** Retrieved chunks are screened and
  quarantined before they reach a prompt.
- **An anomaly is an alarm, not a block.** Spend anomalies are recorded and shouted about;
  only a hard budget or a per-user cap stops a request.
- **History is ordered by the server, never the client.** Messages carry a server-assigned
  `seq`, so a reloaded conversation is presented in the order it actually happened, and the
  freshness label survives the reload.
- **A crash interrupts, it does not fail.** The graph state is checkpointed after every
  superstep, so a run that dies mid-flight resumes without redoing completed work.
- **Nothing is presented as current unless it is dated.** Every answer carries the newest
  source date it actually used, or says plainly that no company sources matched.

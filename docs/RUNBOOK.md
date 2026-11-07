# SALAAR runbook (Phase 1)

## What this phase ships
Repository structure, configuration, authentication, the database schema and the
observability skeleton. There is no LLM, retrieval or agent logic yet.

## Local bring-up
1. `docker compose up -d` — PostgreSQL and Redis.
2. `cp .env.example .env` and set `DJANGO_SECRET_KEY`.
3. `pip install -r requirements/dev.txt`
4. `python manage.py migrate`
5. `python manage.py createsuperuser`
6. `python manage.py runserver`

## Choosing a model provider
The app defaults to the deterministic `fake` provider so it runs with no credentials.
To go live, set `LLM_DEFAULT_PROVIDER`, `LLM_FAST_PROVIDER`, `LLM_STRONG_PROVIDER` and the
matching API key. Production refuses to start with `LLM_ALLOW_FAKE_FALLBACK=False` unless at
least one real provider has a key.

Base URLs and model names are configuration, not constants — confirm them against each
provider's current documentation before pointing production at them.

## Vector search
The `knowledge_chunk.embedding` column is a native pgvector `vector` on PostgreSQL; the
migration creates the `vector` extension and an HNSW index (`vector_cosine_ops`) for you.
On any other backend the column is JSON text and similarity is computed exactly in Python,
which is what the test suite runs against.

Changing `EMBEDDING_DIMENSIONS` or `EMBEDDING_MODEL` changes what the vectors mean. Existing
chunks become incomparable, so re-ingest rather than mixing models in one corpus.

## Retrieval quality
`python manage.py run_eval` prints recall@k, precision@1 and MRR over the golden set and
exits non-zero if any target is missed. CI runs it against PostgreSQL, so the pgvector path
is covered. Re-baseline `TARGETS` only when the embedding model changes — never to make a
failing run pass.

## Agent runs
Each in-scope request with a company context creates an `AgentRun` with one `AgentStep`
per node. The run's state is checkpointed after every superstep, so a process that dies
mid-run is resumable:

```
python manage.py shell -c "
from apps.agents.models import AgentRun
from apps.agents.orchestrator import AgentOrchestrator
run = AgentRun.objects.filter(status='interrupted').first()
list(AgentOrchestrator().resume(run))"
```

Resuming is idempotent: a node whose step is already `done` is skipped, so nothing is
redone. A run is only `done` or `failed` when it needs no further work; `interrupted` and
`retry` are deliberately resumable.

Nodes execute **sequentially** (`AGENTS_MAX_CONCURRENCY=1`). The fan-out topology is intact;
raise the setting only once the checkpoint store is a pooled Postgres connection, because
Django connections are not thread-safe and SQLite refuses concurrent writers.

## Tokens and billing
Every model call is metered into an append-only `TokenLedger`. The balance is the stored
`balance_after` of the newest row, so a read is O(1) and a statement is reconstructable.
Appends lock the user row inside a transaction, so two concurrent charges cannot read the
same opening balance.

An account with a zero balance is stopped at the entitlement gate — **before** retrieval and
before any agent runs — and the stream returns a `limit` event carrying `upgrade_options`.

### Webhooks
Point Razorpay at `POST /v1/webhooks/razorpay` and set `RAZORPAY_WEBHOOK_SECRET`. The handler
verifies the HMAC over the **raw body**, dedupes by event id (`ProcessedWebhook`), and applies
the payment, the subscription and the token grant in one transaction. A redelivery is a
no-op, not a second credit.

If a webhook is rejected with 401, the secret does not match the endpoint's configuration —
check that the value in the Razorpay dashboard and the environment are the same string.

## The interface
`frontend/` is a static app; serve it with any static file server. It must be served over
HTTP, not opened from `file://`, because it uses ES modules. Add its origin to
`CORS_ALLOWED_ORIGINS` or the browser will block the API calls.

For interface work without a backend, set `window.SALAAR_CONFIG = { demo: true }` before
`assets/config.js`. The demo transport emits the same event sequence the server does.

## Conversation history
Every turn is persisted: the user's message before any work starts, the assistant's once the
answer completes. Ordering is by a server-assigned `seq`, assigned inside a transaction that
locks the conversation row, so it is gap-free and stable across a reload.

A refused or blocked request records the user's turn but no assistant answer — there was no
answer to record.

## The hardening gates
Four checks gate a release, and all four are wired into CI:

| Gate | Command | Passes when |
| --- | --- | --- |
| Security | `manage.py check --deploy --fail-level WARNING` (prod settings) | no issues and no warnings |
| Answer quality | `run_evaluation()` | precision, recall and citation accuracy all ≥ 0.80 |
| Service objectives | `manage.py loadtest` | p95 ≤ `SLO_P95_LATENCY_MS` and error rate ≤ `SLO_ERROR_RATE` |
| Retrieval quality | `manage.py run_eval` | recall@3 ≥ 0.85, precision@1 ≥ 0.85, MRR ≥ 0.75 |

The load numbers describe the **framework** path with the deterministic provider — guardrail,
planning, agent graph, streaming — not a vendor's latency. Point `LLM_*` at a real provider to
include model time.

## Live sources
| Symptom | Cause | Action |
| --- | --- | --- |
| Answers say "no sources matched" for ecosystem questions | no source configured | `python manage.py sources` |
| A source shows `last_status=failed` | upstream down, or the URL moved | read `last_error` on the row, then `reingest_sources --source <name>` |
| Documents stop updating | conditional request returning 304 wrongly | clear `state` on the row to force a full fetch |
| Answers cite an old version | supersede did not run | check the `version` and `superseded_by` on the document |

A refresh never raises: a failure is recorded on the source row and the other sources still
run. Beat runs the whole set daily at 03:15 IST.

## Cost controls
Three limits, checked before a request may spend:

- `GLOBAL_DAILY_TOKEN_BUDGET` — a hard stop for the whole service.
- `USER_HOURLY_TOKEN_CAP` — a hard stop for one account.
- `COST_ANOMALY_USER_SHARE` — an **alarm**, not a stop: when one user's share of the day's
  spend crosses it, the event is logged and audited. A false positive that blocks a paying
  customer is worse than a late warning.

## Metrics
`GET /v1/metrics` returns Prometheus text (staff only). Counters cover guardrail actions,
admission blocks, retrieval kept/dropped, provider errors and output verification; histograms
cover per-layer latency and answer faithfulness.

## Deploying
```
tag ─► build & publish ─► migrate (one-off) ─► preflight ─► roll out ─► smoke test
```
Migrations run as a one-off task against the target database, **not** from the web
container's start command — a rolling deploy must not race itself.

`preflight` gates the release and the container start. It fails closed.

### Rollback
Re-deploy the previous image digest. Migrations are forward-only: if the release
included a destructive migration, restore from backup instead.

### Restore drill — run this quarterly, not during an incident
1. `./deploy/scripts/backup.sh /backups` on production.
2. Restore it into a scratch database: `CONFIRM=yes DATABASE_URL=<scratch> ./deploy/scripts/restore.sh <file>`.
3. Point a throwaway API at the scratch database and run `python manage.py preflight`.
4. Time it. An untested backup is a belief, not a backup.

## The model provider is not answering
```bash
python manage.py check_provider --provider sarvam --stream
```
It reports the resolved provider, base URL, model and whether a key is present, then makes
one real call. Read the failure code:

| Code | Meaning | Do |
| --- | --- | --- |
| `provider_auth` | the key was rejected | check the key and its credit |
| `provider_bad_request` | the request shape was rejected | almost always a stale **model name** |
| `provider_timeout` | no answer in time | network, or the provider is slow |
| `provider_unavailable` | 5xx or unreachable | provider-side; the circuit breaker will recover |

## Incidents

Each alert in `deploy/prometheus/rules.yml` names a section here.

### The API is down
1. `curl -fsS https://<host>/v1/health` — liveness only, no database.
2. `curl -fsS https://<host>/v1/ready` — readiness, which touches the database.
3. Check the platform's container state and restart count. A crash loop is usually a
   failed `preflight` (the start command runs it) — read the container logs.
4. If the container is healthy but unreachable, the fault is in the proxy or load
   balancer, not the application.

### Provider errors
`salaar_events_total{event="provider_error"}` is climbing.
1. Identify the provider from the `code` on the event (`provider_timeout`,
   `provider_unavailable`, `provider_auth`).
2. `provider_auth` is a credential problem — check the key and its quota, not the network.
3. `provider_timeout` under load usually means the request is too large; check the
   context assembly before blaming the vendor.
4. The circuit breaker opens per provider after repeated failures and recovers on its
   own; a sustained open circuit means the provider is genuinely unwell.

### Slow answers
p95 generation latency above the objective.
1. Compare `salaar_layer_latency_seconds{layer="generation"}` with the agent layer — a
   slow agent graph is a different fix from a slow model.
2. Check whether retrieval is returning an unusually large context.
3. Confirm the SLO still describes reality before changing anything: the objective was
   set with a deterministic provider.

### Injection attempts
Sustained `guardrail{action="block"}` events.
1. This is usually one actor, not a breach — the requests were refused before any model
   call.
2. Look at the `matched` patterns in the logs and the source IPs.
3. If a *document* is being quarantined repeatedly, the payload is in an upload, not a
   request: find the document in the `verification` events and remove it.

### Ungrounded answers
Mean faithfulness below 0.5.
1. Read a sample of `verification` events with `passed: false`.
2. Usually the retrieval is returning the wrong evidence, not the model misbehaving —
   run `python manage.py run_eval` to check retrieval independently.
3. Confirm the documents behind the answers are current; stale evidence produces
   confident, wrong answers.

### Live sources
| Symptom | Cause | Action |
| --- | --- | --- |
| Answers say "no sources matched" for ecosystem questions | no source configured | `python manage.py sources` |
| A source shows `last_status=failed` | upstream down, or the URL moved | read `last_error` on the row, then `reingest_sources --source <name>` |
| Documents stop updating | conditional request returning 304 wrongly | clear `state` on the row to force a full fetch |
| Answers cite an old version | supersede did not run | check the `version` and `superseded_by` on the document |

A refresh never raises: a failure is recorded on the source row and the other sources still
run. Beat runs the whole set daily at 03:15 IST.

## Cost controls
1. `GET /v1/cost` gives the current position: spent today, the budget, the cap.
2. A global budget exhaustion stops everyone. Raise `GLOBAL_DAILY_TOKEN_BUDGET` only
   after finding out what consumed it.
3. A per-user cap is usually a retry loop in a client, not an abuser.
4. Anomalies are audited as `spend_anomaly`; check the audit log for the account.

### Webhooks
1. `salaar_events_total{event="webhook_rejected"}` means the signature did not match.
2. Compare `RAZORPAY_WEBHOOK_SECRET` with the endpoint's configuration in the dashboard.
3. A redelivery is expected and is a no-op; `ProcessedWebhook` is the dedupe record.
4. If a paying customer has no tokens, check `Payment.status` and the `ProcessedWebhook`
   row before re-sending anything.

## Health
- `GET /v1/health` — liveness. Touches nothing. Use for the container probe.
- `GET /v1/ready` — readiness. Checks the database. Use for the load-balancer target.

## Common failures
| Symptom | Likely cause | Action |
| --- | --- | --- |
| `ImproperlyConfigured: DATABASE_URL must be set` | started with `config.settings.prod` and no env | set `DATABASE_URL`, or use `config.settings.dev` locally |
| `ImproperlyConfigured: DJANGO_SECRET_KEY` | missing or placeholder key, or in production a weak or CI key | run the command in the error, put the result in `.env`, restart. This logs out existing sessions |
| `/v1/ready` returns 503 | database unreachable | check `DATABASE_URL`, then the DB container |
| 401 on every call | missing/expired access token | refresh, or log in again |
| `/v1/chat` returns `refusal` for a normal question | the request matched an out-of-scope rule | check `apps/guardrails/scope.py`; refine the rule or rephrase |
| Every answer comes from the canned text | the fake provider is in use | set a real provider and key |
| `ImproperlyConfigured: At least one real LLM provider` | production with no keys | set `SARVAM_API_KEY` / `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` |
| Stream arrives all at once, not token by token | a proxy is buffering | keep `X-Accel-Buffering: no` and disable proxy buffering |
| Answers never cite company documents | no documents ingested, or ingestion failed | check `GET /v1/documents` shows `status: indexed`, then `POST /v1/search` |
| Every answer says "no company sources matched" | retrieval returned nothing above the filter | confirm the document is `indexed` and the query shares vocabulary with it |
| `run_eval` fails after an embedding change | vectors are no longer comparable | re-ingest the corpus, then re-baseline `TARGETS` |
| A run sits at `interrupted` | the process died mid-run | resume it (see above); the checkpoint is intact |
| A run is `failed` with a worker error | that worker raised | read `GET /v1/runs/{id}`; the failing node and its error are recorded |
| Runs loop and hit the recursion limit | the critic keeps asking for rework | check `AGENTS_MAX_REWORK`; the loop is bounded by it |
| A paying user has a zero balance | the webhook never arrived, or its secret is wrong | check `ProcessedWebhook` rows, then `Payment.status`; replay the event from the dashboard |
| A user was credited twice | should be impossible | the dedupe key is `ProcessedWebhook.event_id`; check for two event ids on one payment |
| `ImproperlyConfigured: RAZORPAY_...` | production with no payment credentials | set the key id, secret and webhook secret |
| The interface loads but every call fails | CORS, or the API base is wrong | add the UI origin to `CORS_ALLOWED_ORIGINS`; check `assets/config.js` |
| The transcript is empty after reload | the API restarted mid-turn | `GET /v1/conversations/{id}`; the user turn is persisted even if the answer was not |
| Nothing renders and the console shows a module error | opened from `file://` | serve it over HTTP |
| Answers come back with `verified: false` | claims not supported by the retrieved evidence | check the `verification` event; usually the sources do not cover the question |
| Sources are being excluded | a document contains instructions | the `verification` event names the quarantined files; clean the document and re-ingest |
| Every request is refused as `usage_limited` | a budget or cap is exhausted | `GET /v1/cost` for the current position |
| `check --deploy` fails | a missing secret or host | the message names the setting |

## Rotating a secret
Secrets live in the environment/vault only. Rotate `DJANGO_SECRET_KEY` by rolling
it out with a brief overlap window; existing access tokens expire within
`ACCESS_TOKEN_LIFETIME_MINUTES`, so plan the rotation around that.

## Incident first steps
1. Grab the `X-Request-ID` from the failing response.
2. Search the logs for that correlation id — it appears on the access log line and
   every downstream line.
3. Check `/v1/ready` and provider status before assuming application fault.

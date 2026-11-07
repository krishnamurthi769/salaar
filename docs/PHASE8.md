# Phase 8 — Deployment

Phase 8 makes the thing runnable by somebody who is not the person who wrote it: one
image, one gate, one place to look when it breaks.

## The platform decision

Argued in full in `deploy/README.md`. In short:

1. **Single VM with Docker Compose** — *recommended to start*. Cheapest correct option,
   one machine to reason about, single-region residency for DPDP.
2. **Managed containers** (ECS Fargate / Cloud Run) — *recommended at scale*. Rolling
   deploys, health-based replacement, autoscaling, no servers to patch.
3. **Kubernetes** — for when you already run it. `deploy/k8s/` holds a working set.

The image, the healthchecks and the preflight are identical across all three, so moving
between them is a deployment change, not a rewrite.

## What shipped

### The container
`deploy/Dockerfile` — two stages, a non-root runtime user, its own `HEALTHCHECK`, and a
`COPY` list that carries only what the API needs. `deploy/gunicorn.conf.py` is tuned for
this workload specifically: a **180-second timeout** (the default 30s would kill a
legitimate streamed answer mid-sentence), threaded workers because the work is I/O-bound,
and periodic worker recycling.

### The gate
`python manage.py preflight` — eight checks, failing closed. It runs in the release
pipeline against the target database and again in the container's start command. It
verifies the database is reachable, migrations are applied, **pgvector is installed**, a
real provider is configured, the plan catalogue is seeded, the objectives and budgets are
set, and the interface is present.

A deployment that cannot answer is worse than one that does not start, because the first
one looks healthy from the outside.

### Compose, proxy and observability
`deploy/docker-compose.yml` (local full stack) and `docker-compose.prod.yml` (single VM,
with a backup loop). `deploy/nginx/frontend.conf` serves the interface and proxies the
API on one origin — which removes CORS from the picture — with **buffering off** so
server-sent events arrive as they are written rather than in one lump.

`deploy/prometheus/rules.yml` holds seven alerts, each with a severity, a `for:` and a
**runbook anchor**. `deploy/grafana/dashboard.json` renders request outcomes, latency
percentiles, faithfulness, guardrail blocks, token spend and admission blocks.

### Backups
`backup.sh` takes a verified logical backup (it runs `pg_restore --list` before declaring
success) and keeps 14 days. `restore.sh` **refuses to run without `CONFIRM=yes`**,
because its failure mode is destroying production. The restore drill is in the runbook:
an untested backup is a belief, not a backup.

### CI/CD
`ci.yml` gates every change: lint, system check, migration completeness, tests, the
answer-quality evaluation, the production deploy check, the retrieval evaluation against
real pgvector, a container build, and a container start that must pass its own preflight.
`deploy.yml` runs on a tag: build and publish with provenance and an SBOM, migrate as a
one-off task, preflight, roll out, smoke test.

## Exit criterion
> Deployment reproducible; CI/CD green; monitoring live; runbook updated.

- **Reproducible** — one image, one compose file, one preflight. Verified here by
  `preflight` passing all eight checks, and by the artifact suite.
- **CI/CD** — both workflows parse, and a test asserts the release path contains a
  preflight and a smoke test and is gated on a protected environment.
- **Monitoring** — alert rules and a dashboard ship as code; every alert's runbook anchor
  is asserted to exist in `docs/RUNBOOK.md`, so an alert cannot page somebody to a
  heading that is not there.
- **Runbook** — incidents, rollback and the quarterly restore drill.

## What I could not verify, and why
**The image has not been built.** The development sandbox has no container runtime. So
the Dockerfile is validated structurally instead: a test parses it and asserts it is
multi-stage, non-root, healthchecked, free of floating base tags, and — the check that
actually matters — that **every `COPY` source exists in the repository**, because that is
what fails a build. It should be built once in CI before you rely on it; that job is
wired into `ci.yml`.

Likewise, the compose files and Kubernetes manifests are validated by parsing and by
asserting their required keys, not by running them.

## Decision D10, one last time
`apps/knowledge/sources.py` is the seam: register an adapter and the nightly
`reingest_sources` job pulls it in and stamps real `source_date`s. **No source is
registered**, because none has been authorised — so the job reports what has gone stale
instead of pretending to refresh it. That is the honest behaviour, and it is the last
open item from the Phase 0 Decision Register.

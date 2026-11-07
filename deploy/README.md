# Deploying SALAAR

## Where to run it — the decision, with the trade-offs

### 1. Single VM with Docker Compose — *recommended to start*
One host running `deploy/docker-compose.prod.yml`: the API, PostgreSQL with pgvector,
Redis, nginx and a backup loop.
- **Pros** — the cheapest correct option; one machine to reason about; you can hold data
  in India with a single region choice; no platform lock-in.
- **Cons** — you own patching, disk, and the failover story. Vertical scaling only.
- **Choose this if** you are pre-revenue and want production discipline without a
  platform bill.

### 2. Managed containers (ECS Fargate / Cloud Run / Container Apps) — *recommended at scale*
The same image, with the platform supplying the load balancer, the database and the
cache.
- **Pros** — rolling deploys, health-based replacement, autoscaling, no servers to patch;
  `ap-south-1` / `asia-south1` keep data resident for DPDP.
- **Cons** — managed Postgres costs more than a volume; the platform's own failure modes
  become yours.
- **Choose this if** you have paying customers and want the deploy to be somebody else's
  on-call problem.

### 3. Kubernetes — *for when you need it, not before*
`deploy/k8s/` holds a working set: a hardened deployment, a service, an ingress with SSE
tuning, an HPA and a nightly re-ingestion CronJob.
- **Pros** — the most control; the manifests here already encode the streaming and
  non-root constraints.
- **Cons** — a cluster is a second product to operate. Two engineers do not need one.
- **Choose this if** you are already running Kubernetes for something else.

**Recommendation:** start with (1), move to (2) when the first paying customers arrive.
The image, the healthchecks and the preflight are identical across all three, so the move
is a deployment change, not a rewrite.

## What a release does

```
tag ─► build & publish image ─► migrate (one-off) ─► preflight ─► roll out ─► smoke test
```

`preflight` runs against the **target** database before any traffic moves, and again in
the container's start command. It fails closed: a deployment that cannot answer is worse
than one that does not start, because the first looks healthy from outside.

## First deployment, by hand

```bash
cp .env.example .env.prod            # fill it in; never commit it
export POSTGRES_PASSWORD="$(openssl rand -hex 24)"

docker compose -f deploy/docker-compose.prod.yml up -d
docker compose -f deploy/docker-compose.prod.yml exec api python manage.py preflight
./deploy/scripts/smoke.sh http://localhost
```

## Secrets

Set by the platform, never in an image or a repository:

| Secret | Purpose |
| --- | --- |
| `DJANGO_SECRET_KEY` | signing; production refuses to boot with the development default |
| `DATABASE_URL` | PostgreSQL connection string |
| `REDIS_URL` | cache and queue |
| `SARVAM_API_KEY` / `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` | at least one real provider |
| `RAZORPAY_KEY_ID` / `_KEY_SECRET` | payments |
| `RAZORPAY_WEBHOOK_SECRET` | makes an inbound webhook trustworthy |

## Rollback

```bash
# compose
docker compose -f deploy/docker-compose.prod.yml up -d --no-deps api@sha256:<previous>

# any platform
re-deploy the previous image digest; migrations are forward-only, so if a release
included a destructive migration, restore from backup instead — see docs/RUNBOOK.md
```

## Backups

`deploy/scripts/backup.sh` takes a verified logical backup and keeps 14 days;
`backup-loop.sh` runs it daily in the compose deployment. `restore.sh` refuses to run
without `CONFIRM=yes`, because the failure mode is destroying production.

**Practise the restore.** An untested backup is a belief, not a backup — the drill is in
`docs/RUNBOOK.md`.

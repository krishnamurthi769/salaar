# Observability — knowing before your customer does

There were metrics and a usage table, but **nothing ever told anyone**. That is the failure
mode that ends trust: a founder at 3am learns about a broken deploy from a confused WhatsApp
message.

---

## The three questions this answers

| Question | Where |
|---|---|
| Is it working right now? | `GET /v1/ops/health` |
| What went wrong, and when? | `GET /v1/ops/alerts` |
| How much have we actually run? | `GET /v1/usage/public` |

---

## Health — one call, no auth

```
GET /v1/ops/health
```

```json
{
  "state": "healthy",
  "window_minutes": 15,
  "requests": 42,
  "failed": 1,
  "failure_rate": 0.024,
  "open_alerts": 0,
  "latest_alert": null
}
```

`state` is one of:

| State | Meaning |
|---|---|
| `idle` | Nothing has run in 15 minutes |
| `healthy` | Under 10% failing |
| `degraded` | 10–25% failing |
| `failing` | Over 25% failing |

**It returns 503 when `failing`.** That matters: a plain uptime monitor — UptimeRobot, a
cron with `curl -f`, anything — treats a 503 as down with no extra logic. You get alerting
for the price of one URL.

It is public and carries no user data, so it is safe to point a monitor at.

---

## Alerts

```
GET /v1/ops/alerts      (staff only)
```

Two rules, deliberately few:

| Rule | Fires when | Cooldown |
|---|---|---|
| `answer_failure_rate` | ≥25% failing over 10 min | 30 min |
| `answer_failure_rate_slow` | ≥10% failing over 30 min | 60 min |

### The three design decisions

**Fire on the rate, not the event.** One failed request is normal. A quarter of them failing
for ten minutes is an outage. Firing per-request would make the alert meaningless.

**Never repeat within the cooldown.** An alert that fires every minute gets muted, and a
muted alert is worse than none. Once a rule fires, it stays quiet for its cooldown — and the
**more severe rule suppresses the less severe one**, so one condition produces one message,
not two.

**A small sample is not a rate.** Below 5 requests in the window, nothing fires. One failure
out of two is 50%, and it means nothing.

### Every alert says what to do

An alert reading "error rate 27%" makes someone go and look. This one reads:

> **Answers are failing**
> 6 of 20 answers failed in the last 10 minutes (30%).
>
> Check the provider status and the last few runs. If the provider is up, the likely causes
> are an expired key, a rate limit, or a bad deploy.

At 3am, that difference is the whole thing.

---

## Turning on delivery

Add one line to `.env`:

```
ALERT_WEBHOOK_URL=https://hooks.slack.com/services/...
```

Any endpoint that accepts a JSON POST works — Slack, Discord, a Zapier hook, your own
endpoint. The body is:

```json
{
  "text": "[CRITICAL] Answers are failing\n\n6 of 20 answers failed...",
  "rule": "answer_failure_rate",
  "severity": "critical",
  "context": {"total": 20, "failed": 6, "rate": 0.3, "window_minutes": 10},
  "fired_at": "2026-11-02T12:00:00+00:00"
}
```

**With no webhook, alerts are still recorded** — visible in the admin and at
`/v1/ops/alerts`. A first install with no webhook is a legitimate state, not a broken one.
But an alert nobody sees is not an alert: set this before real users arrive.

**A failed webhook never loses the alert.** The delivery error is stored next to it, so you
can see both the alert and the reason it did not arrive.

---

## Schedule

| Task | When | Why |
|---|---|---|
| `ops.check_alerts` | every minute | A five-minute outage is five minutes of a customer losing confidence |
| `ops.rollup_usage` | 00:20 daily | "How much have we run?" needs an answer that survives a deploy |

Both run under Celery beat.

---

## What is still missing

Being honest about the ceiling of what exists:

- **No dashboard.** The API answers the question; there is no screen. For one person, the
  endpoint and Slack are enough. For a team, this needs a page.
- **No tracing.** You can see *that* answers failed, not *which stage*. The logs carry the
  stage name; there is no request-scoped trace view.
- **No latency alerting.** The failure rate is watched; a slow answer is not. If p95 drifts
  from 2s to 20s, nothing tells you.
- **No log aggregation.** Logs go to stdout. On one box that is fine; on several it is not.

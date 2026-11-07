# Phase 7 — Hardening

Phase 7 is the difference between a RAG prototype and a platform: it stops bad answers as well
as bad requests, survives an adversary, bounds what it can spend, and can prove all three.

## What shipped

### The output guardrail (`apps/guardrails/output.py`)
Three deterministic checks, because a model reviewing a model is useful signal but not proof:

- **Grounding** — each checkable sentence is tested against the retrieved evidence. A sentence
  is a claim if it asserts a quantity or states a fact; advice and questions are skipped.
  **A quantity that appears nowhere in the evidence makes the sentence unsupported**, however
  well its wording matches — the numbers are what must reconcile.
- **Citation correctness** — if a sentence cites `[1]`, that source must actually support it,
  by the same two conditions.
- **Leakage** — a secret or personal datum in the output fails the check.

The verdict goes on the wire as a `verification` event, so uncertainty is visible rather than
implied. The goal is to make unsupported claims visible, not to promise zero hallucinations.

### The adversarial suite (`apps/guardrails/redteam.py`)
Twelve direct attacks and four indirect ones, each asserted:

- **Direct** — override, reveal, role-hijack, jailbreak, delimiter escape, instruction markers,
  data exfiltration, markdown exfiltration, policy bypass, plus zero-width and Cyrillic
  homoglyph obfuscation. Every one is refused with **zero model calls**.
- **Indirect** — the same payloads hidden inside an uploaded document. Retrieved chunks are
  screened and **quarantined** before any prompt is built, so the payload never reaches the
  model, and the exclusion is reported in the `verification` event.

Text is normalised (zero-width stripped, homoglyphs mapped) before matching, because that is
what walks past a naive pattern.

### Cost controls (`apps/ops/cost.py`)
A global daily budget, a per-user hourly cap, and a spend-anomaly alarm — evaluated **before**
retrieval and before any agent runs. The alarm records and shouts; it does not block, because a
false positive that stops a paying customer is worse than a late warning.

### Metrics (`apps/ops/metrics.py`)
A small in-process registry rendered as Prometheus text at `GET /v1/metrics` (staff only):
guardrail actions, admission blocks, retrieval kept/dropped, provider errors, output
verification, per-layer latency and answer faithfulness.

### The load harness (`apps/ops/management/commands/loadtest.py`)
Runs N requests at C concurrency and **asserts the SLOs**, exiting non-zero if they are missed.

## Exit criterion
> Security & privacy checks pass; eval harness passes targets; load test meets SLOs.

All three were run, not asserted:

| Gate | Result |
| --- | --- |
| `check --deploy` (prod settings) | **System check identified no issues (0 silenced)** — no warnings |
| Answer evaluation | precision **1.0**, recall **0.909**, citation accuracy **1.0** (targets 0.80) |
| Load test, 240 requests at 8 concurrency | error rate **0.0000**, p50 **17.3 ms**, p95 **53.8 ms**, **303 req/s** — SLO p95 ≤ 3000 ms: **PASS** |

## A known limitation, stated rather than hidden
A deterministic checker **cannot** catch a misquote of a number that does appear in the source —
"five percent" against "twenty five percent" shares both its wording and its quantity. That case
is kept in the evaluation set on purpose, named in `KNOWN_LIMITATIONS`, priced into the recall
target, and pinned by a test in `test_output_guardrail.py`. It is what a model-based verifier
would cover in a later pass. Nothing here is tuned to make a number look better than it is.

## Deferred
| Deferred | Phase |
| --- | --- |
| Deployment, CI/CD, monitoring dashboards, runbooks | 8 |

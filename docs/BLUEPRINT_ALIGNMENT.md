# Where we are against the blueprint

Read against `SALAAR_Complete_Product_Technology_Business_Blueprint.pdf` (23 pages), after
the four decisions you made.

---

## The decisions

| Question | Your answer | What it means |
|---|---|---|
| Open Dot runtime | **No** — a reference only | The Django agent engine stays. No `runtime_adapter/`. |
| Backlog vs recommendation | **The recommendation** — one workflow, end to end | Not 18 subsystems. |
| The project report | **Removed** | Judged the wrong bet for the audience. |
| First user | **A handful of real founders, weeks away** | Multi-tenant organisations now. |

Those four answers remove most of the ambiguity in the document. What follows is what that
means concretely.

---

## What the blueprint asked for, and where we are

> **Change of decision.** The bank project report and its screen were removed after review:
> a twelve-field form is an accountant's interface, and the audience runs from a tier-3 tea
> stall to a tier-1 CEO. The deterministic financial engine went with it. Step 4 is therefore
> **not** complete — there is currently no vertical workflow with a document at the end.

### Step 4 — one complete vertical workflow (p21)

> Founder Input → Mission → Mission Planner → Strategy Agent → Market Research Agent →
> Financial Agent → Quality Review → Human Approval → Business Blueprint

| Stage | Status |
|---|---|
| Founder input | **Done** — the Command Centre |
| Mission | **Removed** — no mission object exists now |
| Mission planner | **Done** — the coordinator picks specialists |
| Strategy / Research / Financial agents | **Done** |
| Quality review | **Done** — the Critic |
| Business Blueprint deliverable | **Removed** |
| **Human approval** | **Not built** — the one missing stage |

The workflow no longer ends in a deliverable. That is the gap, and it is the next thing to close.

### The backlog (p22), honestly scored

| # | Item | Status |
|---|---|---|
| 1 | Runtime audit | **Not applicable** — no Open Dot |
| 2 | SALAAR adapter | **Not applicable** |
| 3 | Organisation model | **Done this session** |
| 4 | Agent registry | Partial — agents exist, not versioned |
| 5 | Execution persistence | **Done** — `AgentRun` + checkpoints |
| 6 | Agent Army | Partial — supervisor exists, no collaboration |
| 7 | Knowledge ingestion | **Done** |
| 8 | RAG retrieval | **Done** — dense + keyword, citations |
| 9 | Mission Control | Partial — Missions exist, no task dependencies |
| 10 | Approval service | **Not built** |
| 11 | Live events | **Done** — SSE, ten stages |
| 12 | Co-Work | Partial — chat exists, not shared documents |
| 13 | Workflow engine | **Not built** |
| 14 | Usage accounting | **Done** — tokens, usage table |
| 15 | Billing | Partial — wired, never taken a real payment |
| 16 | Evaluation | **Done** — 115 labelled cases |
| 17 | Security testing | **Done** — 784 tests, tenant isolation |
| 18 | Beta launch | **Not done** — this is the next real step |

**9 done, 5 partial, 4 not built, 2 not applicable.** The blueprint's own backlog is
further along than it assumes.

---

## What I built this session

### 1. Organisations — the tenant boundary

Every row used to belong to a `User`. That breaks the moment two businesses share an
installation: one founder's rent agreement becomes visible to another, and the leak is in a
query nobody thought to check.

- `Organization` and `Membership` with four roles — owner, admin, member, viewer
- `organization` added to all seven models that hold business data
- A backfill migration: one organisation per existing owner, every row attached
- `for_org(model, org)` — **the only way to read business data**, and it fails closed

The tests are adversarial: two founders, two businesses, and an assertion that neither can
see the other's documents or conversations. Plus a test that walks the model registry, so a
**new** model cannot quietly forget the organisation field.

### 2. Vocabulary

| Before | Now |
|---|---|
| Chat | **Command Centre** |
| Reports | **Missions** |
| Generate the report | **Run this mission** |
| Your report | **The deliverable** |

`/v1/missions` is the endpoint; `/v1/reports` still answers so nothing breaks. The model
keeps its class name — a rename migration would touch 50 passing tests for no user-visible
gain. `Mission = ProjectReport` is exported for code that reads better that way.

---

## What is next, in the blueprint's own order

1. **Human approval** — the one missing stage in the workflow. A mission that would commit
   money or send something external pauses and asks. This is what makes "Trust over
   unrestricted autonomy" (p22) true rather than a slogan.
2. **Beta with real founders** — item 18, and the only one that produces evidence.
3. **Agent registry with versions** — so an agent's behaviour can be changed and compared.

Not next: the workflow engine, Co-Work, the marketplace. Those are for after one founder has
completed one mission and paid for it.

---

## The one thing I would push back on

The blueprint's Final Recommendation is right, and its backlog contradicts it. Eighteen
subsystems before one customer is how a product becomes impressive and unused.

The order that works is the one the document itself ends on: **one complete workflow, with a
real founder, before anything else.** We are one approval step away from that workflow being
complete.

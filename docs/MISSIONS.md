# Missions, approval, and the agent contract

The three things the blueprint cross-check said to do first. Two are built; the third needs
people, not code.

---

## 1. Mission + deliverable + approval — **built**

The blueprint's own Step 4 (p21) is the specification:

> Founder Input → Mission → Planner → Agents → Quality Review → **Human Approval**
> → Business Blueprint

Every stage already worked except approval. A founder got a finished document and no moment
to say "no, that is not my business".

### The rule the whole feature exists to enforce

**The system never calls its own work finished.**

```
create → plan → run → DRAFT → *stop* → a person approves → deliverable
```

`POST /v1/missions/{id}/run` runs the agents and then sets the status to
`awaiting_approval`. It cannot set it to `completed`. Only `approve` does that, and only a
member of the organisation with write access may call it.

A viewer cannot approve. A stranger cannot approve. There is a test for both — an approval
is someone taking responsibility, and a viewer has no standing to take it.

### The document cannot be downloaded before approval

`GET /v1/missions/{id}/document` returns **409** until the mission is approved. Nothing final
exists, so nothing final can be taken away.

### The draft says it is a draft

The draft carries a banner: *"This is a draft. It has not been approved, and it is not a
finished plan."* On approval that banner is **replaced** with *"Approved by <name> on <date>."*
A finished document that still announces it is unfinished is worse than no document — it
would go to a bank, an investor or a partner saying the opposite of what was decided.

### The audit trail

Every transition is recorded — created, planned, drafted, approved, rejected, failed — with
who did it. An approval with no name on it is not accountability.

### A rejection needs a reason

Sending work back with no reason teaches nothing, so it is refused. The reason is kept.

### One fix the feature required

The pipeline stops to ask a clarifying question — correct in a conversation, wrong in a
mission. A mission already stated its objective; asking a follow-up into the void produces a
draft that says "could you tell me more?" instead of a plan. `skip_clarify=True` makes the
distinction explicit.

---

## 2. The agent configuration contract — **built**

The blueprint (p4) asks an agent to carry identity, intelligence, knowledge, tools,
permissions, approval policy, budgets and version history. The `Agent` model had the first
three and none of the rest.

**Added:** `model`, `reasoning_effort`, `max_tokens`, `permissions`, `approval_policy`,
`memory_scope`, `budget_tokens`, `timeout_seconds`, `max_iterations`, `version`.

**Permissions default to nothing.** An agent that can act without being told to is an agent
nobody authorised. There is a test asserting the default is empty.

**`AgentVersion`** snapshots behaviour on create and on every change, so a change can be
seen, compared and undone.

One deliberate exception: **moving an agent on the wall does not create a version.** A
version number that moves when you drag an icon is a version number nobody reads.

---

## 3. Beta with real founders — **not built, because it is not a build**

Blueprint item 18. It is the only item that produces evidence, and no amount of code
substitutes for it.

What has to be true before it starts:

- [ ] A mission can be run on the **live** Sarvam API, not the fake provider
- [ ] `make verify-sarvam` passes all five capabilities
- [ ] Alerting has a real webhook, so an outage is known before a founder reports it
- [ ] One founder completes one mission and says the document was useful
- [ ] The terms of "useful" are written down before the founder is asked

What to measure, and it is one thing:

> **Did the founder act on the document?** Not "did they download it" — did they do
> something they would not otherwise have done.

Five founders who acted is the first real evidence this product is worth anything. It is
also exactly the case study a partnership conversation needs.

---

## What this changes in the cross-check

| Module | Before | Now |
|---|---|---|
| 07 Mission Control | Missing | **Partial** — objective, plan, status, audit trail. No tasks, dependencies or deadlines |
| 10 Reports & Blueprint | Missing | **Partial** — a business blueprint with approval. Not the other five deliverables |
| 12 Governance | Mostly there | **Mostly there** + approval service and agent versioning |

Still missing, and still correctly deferred: the workflow engine, business analytics,
outbound integrations.

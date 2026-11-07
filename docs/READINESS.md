# Is this strong enough to ask Sarvam for more?

An honest assessment, written to be read by someone deciding whether to put money behind
this — including us.

---

## The short answer

**Not yet. But the gap is smaller than it feels, and it is not where you think it is.**

The instinct after a week of bugs is "the product is broken everywhere". Measurement says
otherwise. What follows is what was checked, what it found, and what is genuinely missing.

---

## What was actually measured

### Static security audit — 1,700 lines of Python

| Check | Result |
|---|---|
| `SECRET_KEY` default | **Guarded.** `config/settings/signing_key.py` refuses missing and placeholder keys in development and production, and weak or CI keys in production |
| Production `DEBUG` | **Forced False** in `prod.py` |
| Raw SQL injection | **All parameterised** — every `cursor.execute` takes a params list |
| Outbound calls without a timeout | **None.** All have one |
| Views without `permission_classes` | **None.** `IsAuthenticated` is the DRF default |
| Django `check --deploy` | **0 issues** |

Four of my own audit findings were **false positives in the auditor**, not in the product.
That is worth saying plainly: the first version of this audit cried wolf, and the code was
fine. An audit you do not verify is worse than no audit.

### So the security fear is misplaced

There is no pile of holes. What exists is a product with real engineering discipline in the
places that are easy to get wrong — auth defaults, SQL, timeouts, production guards.

---

## What is genuinely missing

These are the things that separate "works on my machine" from "runs a business".

### 1. Speed — the real complaint, and it was real

Every answer ran its specialists **one at a time**. Four specialists at ~2s each is **eight
seconds of waiting** before the composer even starts. That is most of why an answer felt slow.

The ceiling existed for a good reason — SQLite refuses concurrent writers — but it applied
in production too, where PostgreSQL has no such problem.

**Fixed:** the ceiling is now auto-detected. 1 on SQLite, 4 on PostgreSQL. Production gets
the parallel fan-out it should always have had.

**Still missing:** nobody has measured a real end-to-end answer against the live API. The
usage table records p50/p95 latency, but it has no real data in it yet.

### 2. Observability — the biggest gap

There are metrics, a usage rollup, and structured logs. There is **no alerting**. Nothing
tells you at 3am that answers are failing. A paying customer discovering an outage before
you do is the failure mode that ends trust.

**Missing:** error-rate alerting, a dashboard, an on-call path.

### 3. Load — never tested

No load test. Nobody knows what happens at 50 concurrent users, or where the first
bottleneck is. The starter-tier rate limits will be the first wall, and hitting it in
production with real users is a bad way to learn.

**Missing:** a load test, and graceful behaviour when the provider throttles.

### 4. Payments — never taken a rupee

Razorpay is wired and mocked. It has never processed a real payment, never handled a
webhook from the real service, never dealt with a refund or a failed mandate.

**Missing:** one real transaction, end to end, with a real card.

### 5. The tool loop — agents cannot act

Agents can be *given* tools but cannot call one mid-run. So every answer is text. The thing
that makes an assistant worth paying for — "find me the GST deadline and put it in my
calendar" — is not possible yet.

**Missing:** the whole tool-execution path.

### 6. Deployment — one box, no rollback

There is a Dockerfile and a compose file. There is no CI, no staging environment, no
migration rollback plan, and no backup restore that has been tested.

**Missing:** all of it.

---

## What that means for the Sarvam conversation

The honest framing: **you do not need to be finished to talk to them. You need to be
credible.**

Credibility here is four things, and you have two:

| Signal | Status |
|---|---|
| A real product using their APIs properly | **Yes** — five capabilities, all verified live |
| Evidence you actually run | **Partly** — the table exists, the data does not yet |
| A specific story about who it is for | **Yes** — tea stalls to CEOs, in their language |
| Something that would make a good case study | **Not yet** — needs real users |

The gap is **usage**, and usage needs users, and users need the product to be fast and
reliable. Which is why the order below matters.

---

## What to do, in order

**Next two weeks — make it trustworthy**

1. Measure one real answer end to end. Time every stage. Publish the number.
2. Add error-rate alerting. One webhook to your phone is enough to start.
3. Load test at 20 concurrent users against the real API. Find the wall before a customer does.
4. Fix what those three find. Do not add features.

**Then — make it sellable**

5. Take one real payment, end to end.
6. Get five real users. Watch them use it. Fix what confuses them.
7. Publish the usage numbers.

**Then — ask Sarvam**

8. Write to them with the numbers, the story, and the case-study offer.

---

## The one thing to stop doing

Do not add features until 1–4 are done. Every feature added now is another surface that
breaks in front of a user, and the thing that kills a small product is not missing features
— it is being unreliable in the first week.

# What to take from open-dot, and what to leave

A second read of `composio-community/open-dot` at commit `f838e17`, against what SALAAR
actually is. The first pass took the permission ladder; this one asks what else closes the
gap between "an advisor that writes a plan" and "an agent that gets the work done".

---

## The gap that matters

SALAAR today is a **very good advisor**. It reasons, cites, structures, shows its work, and
says what it rests on. Then it hands the answer back and the founder does everything.

That is the real product gap, and no amount of prompt tuning closes it. A startup engineer
is judged by what got **done**: the GST registration filed, the WhatsApp campaign sent, the
supplier comparison in a spreadsheet, the invoice chased.

open-dot is a different product — a personal agent that drives a computer — but its
architecture answers exactly this question. What follows is what to take.

---

## Already taken this turn

| Idea | Where it lives now | Why it mattered |
|---|---|---|
| **User-authored rules** — "when the agent wants to X, allow / ask / never" | `apps/agents/policy.py` | A founder thinks "never email a customer without asking", not `WORKSPACE_WRITE`. This is the layer that makes an acting agent tolerable. |
| **`describe()` on every tool** — the action in the user's words | `apps/agents/tools.py` | "run `rm -rf build`" is reviewable. `fetch_url` is not. Rules and approval cards both need it. |
| **Strictest rule wins** | `review()` | Ambiguity must resolve toward asking, never toward acting. |

**The property that makes it safe:** a rule can **restrict** an action, never **widen** it.
A user who writes "allow fetching 127.0.0.1" still cannot reach their metadata endpoint,
because the risk ladder is checked underneath. That is a test, not a comment.

---

## The next five, in the order I would build them

### 1. The model-driven tool loop — the actual gap

The registry, the policy, the executor and the recording all exist. What does not exist is
an agent **asking for a tool mid-run** and getting the result back.

open-dot's loop: model returns tool calls → the runtime executes them → results go back →
repeat until the model stops or `MAX_STEPS` (60) is hit.

For SALAAR the budget should be far tighter — **8 steps**, because a business answer that
needs 60 round-trips has gone wrong. That is a product decision, and it belongs in the code
as a named constant, not in a prompt.

*Blocks:* every capability below.

### 2. `precheck()` — fail before the policy, not after

open-dot runs a check **before** rules and approval: is the app connected, does the user
have any documents, is this even possible? It returns a sentence that becomes the tool's
output.

Without it, a run asks the user to approve sending an email, they say yes, and *then* learns
the mailbox was never connected. The approval card is a promise; `precheck` stops us making
promises we cannot keep.

### 3. `pause` — a tool that stops the run

open-dot has three: `question`, `approval`, `connect`. The run halts, the UI renders a card,
and the answer resumes the run later.

SALAAR already asks clarifying questions, but only *before* the work. The more valuable
version is asking *during*: "I can draft the supplier comparison — which of these three do
you already buy from?" That needs the run to be resumable from a stored state, which
`/v1/runs/{id}/resume` already exposes and nothing yet calls.

### 4. The run inbox and the `after` queue

open-dot's `RunState` holds a queue of messages that arrived while the agent was busy, and
a list of callbacks to run after the current turn. An approval answered in a different
conversation re-enters the run.

SALAAR drops a message sent mid-answer. For a founder on a phone that is common — they ask,
think of a second thing, send it. Right now the second message is lost or starts a new run.

### 5. `snapshot()` — say what you can actually do

open-dot's snapshot reports the model, whether Docker is present, whether the key is set and
**where it came from**, and which integrations are signed in. It is the difference between
"it's not working" and "your Sarvam key is missing".

SALAAR has `/v1/health` and `/v1/ready`, which answer for a load balancer. A capability
report for the **user** — documents indexed, embedder live, provider reachable, voice
configured — is a different thing and would have saved several rounds of debugging.

---

## Worth taking later

| Idea | What it gives SALAAR |
|---|---|
| **Skills** — named, reusable instruction blocks per agent | A "GST registration" skill the founder can attach, versioned like the agent prompts |
| **Memories with kinds** | SALAAR stores conversation history but not *facts*: "we sell only in Telangana", "our rent is ₹18,000". That is what makes the tenth answer better than the first |
| **Routines** — scheduled runs | "Every Monday, compare last week's sales to the week before." A business advisor that only speaks when spoken to is a search box |
| **Triggers** — event-driven runs | A new document arrives, a feed updates → the agent reacts |
| **Channels** — a room with a lead agent and @mentions | Several specialists visible in one thread, instead of one voice claiming to be a team |
| **An event bus** | The UI already infers progress from SSE; a bus makes it push-based and exact |

---

## What not to take

**The computer layer** — `browser.ts`, `shell.ts`, `dom-actions.ts`, `cdp-helper.ts`. This
is 1,200 lines to drive a desktop, and it is the right answer for a personal agent that
operates your machine. SALAAR's user is on a phone in Warangal. The useful equivalent is
not a browser under the agent's control but **integrations**: WhatsApp Business, GST portal,
Razorpay, Google Sheets, Tally. Those are APIs, not screenshots.

**The Electron shell.** SALAAR is a web app with an Indian audience on mid-range Android.
A 200 MB desktop download is the wrong shape.

**The `DangerFullAccess` rung.** Already refused, and staying refused.

**A Rust rewrite.** The bottleneck is not the runtime.

---

## The honest summary

open-dot is a **general-purpose agent that acts on a computer**. SALAAR should be a
**narrow agent that acts on an Indian business** — fewer capabilities, far deeper in each.

The temptation is to copy the surface: a browser, a shell, sixty steps. The value is in
copying the *discipline*: rules the user writes, a check before every action, a run that can
pause and resume, and a system that tells you honestly what it can and cannot do.

Build the tool loop next. Everything else on this list is downstream of it.

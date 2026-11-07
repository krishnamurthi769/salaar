# Agents, tools, and the risk ladder

## Every agent has its own instructions

Before this change all four specialists received one paragraph with two words swapped, so a
Finance agent and a Marketing agent produced interchangeable output. Each now carries a body
of instruction written for its job, plus a version:

| Agent | Version | What it is told to do differently |
|---|---|---|
| Research | `retrieval@v1` | Cite by source number; a claim with no number is an assumption, not a finding. Carry dates. Report disagreements instead of averaging them. |
| Finance | `analysis@v1` | Show the arithmetic. State every assumption as a number and name the one the conclusion is most sensitive to. Work in lakhs and rupees, never silently annualise or convert to dollars. |
| Strategy | `strategy@v1` | Sequence by dependency, not importance. Put the first irreversible decision as late as it can safely go. A milestone needs a date and a test. |
| Marketing | `marketing@v1` | One channel, not five. Three numbers per experiment: cost, duration, stopping rule. Assume no marketing team. |

The fingerprint (`analysis@v1`) is logged on every worker call and stored on
`AgentStep.prompt_version`, so a change to how an agent thinks can be compared against the
answers it gave before.

## The risk ladder

```python
class Risk(StrEnum):
    READ_ONLY       # may read, may not change anything
    WORKSPACE_WRITE # may write to the user's own workspace
    PROMPT          # needs a human yes, every time
```

**There is no `DangerFullAccess`.** open-dot ends its ladder there because a coding agent
sometimes needs to run arbitrary commands. SALAAR never does, so the rung does not exist and
no configuration mistake can reach it.

**Privilege is `privilege_rank()`, a function** — not the enum's declaration order. The
ladder can be reordered for readability without silently widening access.

**The decision is made in Python, before the call.** The model cannot argue its way past it,
and a denial is returned as a typed error rather than something the agent might retry around.

### Required privilege is computed from the arguments

`fetch_url` is read-only for a public page and requires a human for anything else:

| Target | Decision |
|---|---|
| `https://example.com/a` | `ALLOW` |
| `http://127.0.0.1/admin` | `ASK` |
| `http://169.254.169.254/latest/meta-data` | `ASK` — this endpoint hands out cloud credentials |
| `file:///etc/passwd` | `ASK` — the scheme is not http(s) |
| `drop_tables` (no such tool) | `DENY` |

`ASK` is never granted automatically, so no grant level makes an internal fetch automatic.

### Every attempt is recorded

Denials are persisted as `ToolCall` rows alongside successes. An agent that keeps trying to
do something forbidden is a signal, and it is invisible if denials vanish.

## The calculator

Arithmetic only, parsed with `ast` — never `eval`. `__import__`, attribute access, `exec`
and exponents above 12 are refused. A calculator that can reach the filesystem is not a
calculator.

## What is not built yet

The tools are **executable and gated**, but the model-driven tool loop is not wired: no
agent currently asks for a tool mid-run. The registry, the policy, the executor and the
recording are all in place — `ToolPolicy.run()` is the entry point a tool-calling loop would
use. Wiring it needs a decision about how many round-trips a run may spend, which is a
product question rather than a code one.

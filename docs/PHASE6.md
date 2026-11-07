# Phase 6 — Frontend

Phase 6 makes SALAAR usable: a conversation that survives a reload, an interface that shows
its work, and an answer that carries its sources.

## What shipped

### Conversation persistence (backend)
Every turn is written down. The user's message is persisted **before any work starts**, so a
crash mid-run still leaves an accurate transcript; the assistant's is written once the answer
completes, carrying its `as_of` and its citations.

Ordering is by a server-assigned `seq`, allocated inside a transaction that locks the
conversation row — so it is gap-free, duplicate-free and stable, and the client never sorts
anything. A `conversation_id` belonging to another account is treated as absent rather than
as an error, because a 404 that confirms existence is itself a leak.

Endpoints: `GET /v1/conversations` (searchable, pinned first), `GET /v1/conversations/{id}`,
and `POST /v1/chat` now accepts and returns a `conversation_id` (the `conversation` SSE event
arrives first, so a client can hold onto it even if the stream is cut).

### The interface (`frontend/`)
A dependency-free static app — HTML, CSS and native ES modules — consuming the same SSE
contract:

- **Chat** — the answer streams token by token into an `aria-live` log region.
- **Agent activity** — `step` events render as a live list, so the user sees the plan, each
  specialist, the critic and the assembly, with failures called out rather than hidden.
- **Clarify chips** — questions arrive as options, the recommended one marked, one click to answer.
- **Citations and freshness** — sources attach to the answer with their `as_of`, and the
  message carries a "Knowledge as of" label.
- **Visual answers** — `visual` events render as inline SVG charts, labelled with the numbers
  they plot.
- **Usage** — balance, plan, statement and upgrade cards, always visible in the top bar.
- **Documents** — upload a file or paste text, see what is indexed and how fresh it is.
- **Theme** — light and dark, following the OS by default and remembered.

### Accessibility
The transcript is `role="log"` with `aria-live="polite"` so answers are announced without
stealing focus; a skip link; visible focus rings; labelled inputs; a `role="progressbar"`
quota; charts carry the underlying numbers in their `aria-label`; and
`prefers-reduced-motion` disables every animation.

## Exit criterion
> History correct on reload; visuals render natively; a11y pass.

- `apps/conversations/tests/test_history.py` — `seq` is gap-free; a transcript reloads in the
  same order; another user's conversations are neither listed nor reachable.
- `apps/pipeline/tests/test_conversation_persistence.py` — a full turn is persisted with its
  `as_of` and citations; a second turn appends; a refusal records no assistant answer.
- The interface was driven in a real browser: 9 screens captured across light and dark, the
  stream, the clarify path and the refusal path, with **zero console errors and zero failed
  requests**; the agent panel rendered all six steps; the chart, citations and `as_of` label
  all appeared.

## A deliberate deviation, stated plainly
**This is not the Next.js app the Phase 0 document recommended.** The development sandbox
has a 2 GB memory ceiling; `npm install` segfaulted and the Next.js compiler fell back to a
WebAssembly SWC that could not allocate. Shipping a Next.js tree that had never been compiled
would have been a guess presented as a deliverable, so I built the interface as a static app
and verified it end to end in a browser instead.

What that costs: no server-side rendering, no React ecosystem, and `recharts`/`framer-motion`
are replaced by inline SVG and CSS animation. What it keeps: the API contract, the component
boundaries, the theme and the accessibility behaviour are all unchanged, so porting to Next.js
is a mechanical port rather than a redesign. If you want the Next.js app, it should be
generated and built in an environment with enough memory — say so and I will write it.

## Deferred
| Deferred | Phase |
| --- | --- |
| Output guardrail: grounding/faithfulness scoring, injection adversarial suite | 7 |
| Load testing, cost controls at scale | 7 |
| Deployment, CI/CD, monitoring, runbooks | 8 |

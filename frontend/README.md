# Salaar — frontend

The chat interface for SALAAR: ask a question, watch the work happen, get an answer
that cites its sources and states how fresh they are.

## What it is, and what it is not

This is a **dependency-free static application** — HTML, CSS and native ES modules.
It talks to the Django API in `../` over the same server-sent-event contract the
backend emits.

It is *not* the Next.js app the Phase 0 document recommended. That could not be built
in the development sandbox (a 2 GB memory ceiling made both `npm install` and the
Next.js compiler fail), and shipping a Next.js tree that had never been compiled would
have been a guess dressed up as a deliverable. The API contract, the component
boundaries and the theme are all unchanged, so moving this to Next.js later is a port,
not a redesign. See `docs/PHASE6.md`.

## Running it

```bash
# 1. the API
cd .. && python manage.py migrate && python manage.py runserver 0.0.0.0:8000

# 2. the interface (any static server; modules need http, not file://)
cd frontend && python3 -m http.server 3000
# open http://localhost:3000
```

The API must allow this origin — `CORS_ALLOWED_ORIGINS` in the backend settings already
includes `http://localhost:3000`.

## Reviewing the interface without a backend

Set `demo: true` before `assets/config.js` loads and the app uses a local scripted
stream that emits the real event sequence:

```html
<script>window.SALAAR_CONFIG = { demo: true };</script>
<script src="./assets/config.js"></script>
```

Nothing else changes — the UI never branches on which transport is running.

## Layout

```
index.html        the conversation, with the agent roster and engine status
wall.html         the emblem wall — every agent as an arch
connectors.html   what feeds the knowledge base
documents.html    what Salaar is allowed to read
usage.html        plan, balance, statement, upgrades
login.html        sign in / sign up
assets/
  theme.css       the shared design system (tokens + components)
  app.css         layout for the pieces the marketing site did not need
  config.js       runtime configuration
  api.js          the API client and the SSE parser
  demo.js         the scripted transport
  ui.js           shell, theme, formatting, charts, toasts
  chat.js         the transcript, agent activity, clarify chips, citations
  engine.js       the agent roster, the engine status strip, live agent state
  connectors.js   the connector list, and connecting a new source
  wall.js         the emblem wall: niches, status, parallax
  emblems/        arch.webp, butterfly.webp, peacock.webp — swappable artwork
  usage.js        usage surface and upgrades
  documents.js    document list and upload
  login.js        auth
```

## What the interface shows

The engine is not a black box. Four things are on screen that used to be invisible:

- **The roster** — Coordinator, Research, Finance, Strategy, Marketing and Critic, always
  visible in the right rail. The ones a given question needs are highlighted; each one
  lights up as it works and settles when it is done.
- **The engine strip** — which provider and model are answering, and which capabilities
  are switched on. If no real provider key is configured it says **placeholder** rather
  than pretending.
- **Connectors** — every source that feeds the knowledge base, its scope, its last run and
  how many items it contributed.
- **Attachments in the chat** — drop a file on the conversation or use the paperclip, and
  it is ingested before you ask, so the answer cites it.

## The wall

Every agent is a niche in a facade of arches. The arch is the frame; the creature lives
in it — which is why one piece of artwork produces the whole wall: the frame is drawn by
masking a panel with the arch's alpha channel.

Two of the three emblems are **masks**, so they take their colour from the agent:

- **butterfly** — monochrome pointillism, recoloured with the agent's accent
- **arch** — a solid silhouette, recoloured the same way
- **peacock** — fixed artwork, drawn as an image

Status is carried by motion rather than a badge: idle is still, working bobs and glows,
waiting bobs slower, paused desaturates. All of it stops under `prefers-reduced-motion`.

Swapping the artwork is a file replacement in `assets/emblems/`, never a code change.

## Accessibility

- The transcript is a `role="log"` region with `aria-live="polite"`, so a screen
  reader announces the answer as it streams without stealing focus.
- Every control is reachable by keyboard; `Enter` sends, `Shift+Enter` adds a line,
  `Esc`-equivalent Stop button aborts a run.
- A skip link, visible focus rings, labelled inputs and a `role="progressbar"` quota.
- Charts are inline SVG with an `aria-label` carrying the underlying numbers, and
  `prefers-reduced-motion` disables every animation.

## Known limits

- The access token is kept in `sessionStorage`. That is acceptable for a prototype but
  a production deployment should move to httpOnly refresh cookies.
- Conversation history is listed for the current conversation only; the sidebar
  endpoint exists (`/v1/conversations`) and is used after the first turn.

# How to see what changed

A feature with no surface looks like no feature. This file says where each thing lives and
the exact command that proves it works.

## 1. Start it

```
cd salaar
python3 manage.py migrate
./run.sh          # or: python manage.py runserver  +  a static server for frontend/
```

Open `http://localhost:8000/index.html`, sign in, and look at the chat page.

## 2. What is on screen

| Where | What |
|---|---|
| Under the nav, right | **ANSWER IN** and **DOCUMENT STYLE** — the language and the PDF theme |
| Chat header, right | **Share** and **Export chat** — a link, or the whole conversation as a PDF |
| Right rail, above Recent | **Check-ins** — the weekly check, off by default |
| Right rail | **The agents** — which specialists ran, and their state |

## 3. Check-ins, step by step

1. In the right rail, find **Check-ins**. It says `off`.
2. Click `off` → it becomes `on`, and the block says *"Nothing new this week."*
3. Upload a document in **Documents**.
4. Run the scheduled check once, without waiting for the week:
   ```
   python3 manage.py shell -c "from apps.routines.tasks import run_check_ins; print(run_check_ins())"
   ```
5. Reload the chat page. A card appears: *"New document: …"* with **Look into it** and
   **Dismiss**.

The card is a suggestion. Nothing was sent, spent or changed — a routine runs as
`ROUTINE`, which caps it at read-only.

## 4. The evals

```
make evals          # or: python3 evals/run.py
```

That prints the number with today's date. `python3 evals/run.py refusal -v` shows every
failing case with its reason. `make evals-build` regenerates the labelled sets after you
edit `evals/build_sets.py`.

## 5. The tests

```
make test           # SQLite, fast
make test-pg        # PostgreSQL with pgvector
make test-all       # both — what CI should run
```

## 6. If a change does not appear

The frontend is plain files served statically, and the browser caches them.

1. **Hard-refresh**: Ctrl+Shift+R (Cmd+Shift+R on a Mac).
2. **Confirm you are on the new code**: `git log -1` or check the file date.
3. **Confirm the API is current.** Do not open an authenticated endpoint in a browser tab —
   a tab sends no `Authorization` header, so `/v1/routines` answers
   `{"code": "not_authenticated"}` even when everything is fine. That 401 is the endpoint
   working correctly.

   Instead, check the endpoint **with the token the app already holds**. Sign in, then paste
   this into the browser console on the Salaar page:

   ```js
   const base = (window.SALAAR_CONFIG?.apiBase || "").replace(/\/$/, "");
   fetch(base + "/v1/routines", {
     headers: { Authorization: "Bearer " + sessionStorage.getItem("salaar.access") },
   }).then(r => r.json()).then(console.log);
   ```

   (The `base` matters only if you serve the frontend separately from the API. When Django
   serves both on port 8000 it is an empty string and the path is enough.)

   You should see `{ routine: {...}, findings: [...] }`. If you see `not_authenticated`
   there too, the session has expired — sign in again. If you see a **404**, the server is
   running an older checkout.
4. **Restart the server** after a Python change — Django's autoreloader usually catches it,
   but a `.env` or settings change needs a full restart.

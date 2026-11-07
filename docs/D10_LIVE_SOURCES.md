# Decision D10 — live knowledge sources

## The decision

**SALAAR's freshness guarantee is only as good as the sources behind it.** Until now no
source was authorised, so the honest behaviour was to label every answer with an `as_of`
date and report what had gone stale rather than pretend to refresh it. D10 is the decision
about *which* upstreams are authorised, and under what licence.

**What I have done:** built the machinery so that adding an authorised source is a
configuration change — an entry in `KNOWLEDGE_SOURCES`, or a row in the admin. No code, no
deployment.

**What only you can do:** decide which sources are authorised and confirm their terms of
use. I cannot make that call, and I will not invent an integration with a data provider I
have not been given access to.

## What a refresh now guarantees

| Guarantee | How |
| --- | --- |
| An unchanged feed costs one request | Conditional `GET` with `If-None-Match` / `If-Modified-Since`; a `304` writes nothing |
| An unchanged item is not re-embedded | The ingested text is hashed and compared |
| A changed item is versioned, not overwritten | A new `Document` at `version + 1`; the old one becomes `superseded` |
| Retrieval never serves a stale version | Only `status = indexed` is searchable — enforced in the query |
| One broken source fails alone | Each source is refreshed in its own error boundary; the failure is recorded on the row |
| A hostile document is not evidence | Retrieved chunks are still screened and quarantined (Phase 7) |
| Failures are visible | `salaar_events_total{event="source_refresh"}` and `salaar_source_documents_total` |

## The three adapter kinds

| Kind | Use it for | Configuration |
| --- | --- | --- |
| `rss` | News, funding announcements, policy updates — how most ecosystem data arrives | `url`, `limit`, `max_chars`, `headers` |
| `json_api` | An authorised endpoint, mapped by field rather than by code | `url`, `items_path`, `title_field`, `text_field`, `id_field`, `date_field`, `url_field` |
| `file_drop` | Licensed dumps and partner deliveries as files | `directory`, `pattern`, `recursive` |

## Adding a source

**1. Configure it.** In your environment:

```bash
KNOWLEDGE_SOURCES='[
  {"name": "ecosystem-news", "kind": "rss",
   "url": "https://example.com/feed.xml",
   "config": {"limit": 25},
   "access_scope": "public", "visibility": "shared"}
]'
```

**2. Sync and check it.**

```bash
python manage.py sources --sync
python manage.py sources
```

**3. Run it.**

```bash
python manage.py reingest_sources --source ecosystem-news
```

Or leave it to the schedule — Celery beat refreshes everything daily at 03:15 IST.

## The shared corpus, and why it needed a change

An ecosystem source is useful only if every account can read it. Until now retrieval
filtered strictly by owner, so a public source would have been visible to exactly one
account — or would have needed a private copy per user, which is both wasteful and wrong.

So a document now carries a **visibility**:

- `private` — a user's own upload. Visible to its owner, and to nobody else.
- `shared` — the ecosystem corpus. Visible to every authenticated account.

`shared` documents are written **only** by a source refresh or an administrator. The upload
path cannot create one — `ingest_document` defaults to `private`, and the source refresh is
the only caller that passes `shared`.

This is enforced in the query, not after it: `apps/knowledge/index.py` holds the single
authorisation predicate, and both the pgvector and the fallback backends use it.

## A bug this work uncovered

**Retrieval never filtered by document status.** A document that failed to index, or a
version that had been superseded, still had chunks in the searchable table — so a stale or
broken version could be served as evidence. It is now filtered in the query
(`d.status = 'indexed'`), and three tests pin it: a failed document, a processing document
and a superseded version are each asserted unreachable.

It survived 252 passing tests because nothing had ever created a document in a non-indexed
state and then searched for it. Superseding is what made it reachable.

## What is still not done

- **No source is registered.** `KNOWLEDGE_SOURCES` is empty, so `reingest_sources` reports
  the staleness position rather than refreshing. That is the correct behaviour until you
  authorise one.
- **Rate limits are per-host and polite, not negotiated.** If a provider publishes a
  crawl-delay or a quota, set `SOURCE_FETCH_MIN_INTERVAL` and `limit` accordingly.
- **No incremental cursor beyond ETag.** A source that paginates needs `items_path` plus
  its own paging parameter, which the JSON adapter does not yet express.
- **Licence and attribution are your call.** If a source requires attribution in the
  answer, that belongs in the citation rendering, and it is not built.

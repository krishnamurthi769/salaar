# Phase 3 — RAG

Phase 3 gives SALAAR a grounded memory: ingest a founder's documents, retrieve the
relevant passages at answer time, and attach the sources and their dates to every
answer.

## What shipped

### The vector layer
- **`fields.VectorField`** is the only place that knows the backend. On PostgreSQL it is a
  native pgvector `vector` column (so search uses the `<=>` operator and an HNSW index);
  elsewhere it is JSON text and similarity is computed exactly in Python. That is what lets
  the same code run on Postgres in production and SQLite in tests.
- **`index.py`** has two implementations of each primitive, chosen by `connection.vendor`:
  `PgVectorIndex` / `PythonVectorIndex` for dense search, and `PgKeywordIndex` /
  `PythonKeywordIndex` for lexical search. **Authorization is part of the query in both** —
  never a post-retrieval filter.

### Embeddings
`FakeEmbedder` is deterministic and semantic enough to make retrieval tests meaningful (it
hashes tokens into a fixed-width vector, so shared vocabulary scores higher). `OpenAIEmbedder`
covers any OpenAI-compatible embeddings endpoint. The default is the fake one, so the whole
pipeline runs with no keys.

### Ingestion
`extract → clean → chunk → embed → store → index`. Chunking is paragraph-first with a
sentence fallback and an overlap, because a fact that straddles a boundary must be
retrievable from either side. Every chunk keeps `source_ref`, its document's `source_date`
and an `access_scope`.

### Retrieval
Hybrid and staged: **authorise → retrieve (dense + lexical) → fuse (reciprocal rank fusion)
→ rerank (lexical overlap + freshness prior) → label**. A document older than
`KNOWLEDGE_FRESHNESS_DAYS` is flagged `stale` and down-weighted, and the result carries an
`as_of` — the newest source date actually used.

### API
- `POST /v1/documents` — upload a file or inline text
- `GET /v1/documents`, `GET/DELETE /v1/documents/{id}`
- `POST /v1/search` — inspect what retrieval would return, without generating

### Evaluation
`apps/knowledge/evaluation.py` computes **recall@k, precision@k and MRR** over a golden set
that deliberately includes an old document (freshness) and a query whose wording does not
match its target (semantic retrieval). `python manage.py run_eval` prints the report and
exits non-zero if targets are missed; a test asserts the same, so retrieval cannot silently
regress.

## Exit criterion
> Recall/precision targets met; every answer cites sources with as-of.

- `apps/knowledge/tests/test_evaluation.py` asserts recall ≥ 0.85, precision ≥ 0.40, MRR ≥ 0.75.
- `apps/pipeline/tests/test_citations.py` asserts the stream emits `citation` events carrying
  a title, a `source_ref` and an `as_of`, that the `done` event repeats them, that the
  evidence is actually placed in the prompt, and that an answer with no matching sources
  says so instead of inventing one.

## Still open: Decision D10
"Never stale" is only as good as the sources behind it. This phase makes freshness
*visible and enforceable* (source dates, TTL-aware ranking, an `as_of` on every answer, and
an explicit "no company sources matched" path), but it cannot make a source *live*. Feeding
authorised live sources in is a matter of registering an extractor and a re-ingestion
schedule — the seam exists, the source does not.

## Deferred
| Deferred | Phase |
| --- | --- |
| LangGraph orchestrator, workers, critic, memory, durability | 4 |
| Token metering ledger, subscriptions, Razorpay | 5 |
| Output guardrail: grounding/faithfulness checks and visual payloads | 6–7 |

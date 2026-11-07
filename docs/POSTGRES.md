# Running the suite against PostgreSQL

Every test in this project ran on SQLite until now. SQLite is a different database with
different semantics, and a suite that only ever touched it proved the code worked on
SQLite — not in production.

## One command

    pip install pgserver          # ships PostgreSQL binaries, no system install
    make test-pg

`pgserver` starts a throwaway server, the settings point the suite at it, and the tests
run against real PostgreSQL with pgvector.

To use a server you already have:

    export TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/salaar_test
    pytest -q --ds=config.settings.postgres_test

## What only PostgreSQL can prove

| Guarantee | Why SQLite cannot show it |
|---|---|
| The embedding column is a real `vector(1536)` | SQLite stores it as text and never checks |
| The HNSW index exists and cosine ordering is correct | No vector type at all |
| A wrong-width embedding is refused at write | Silently accepted, then unsearchable |
| A duplicate email fails at the database, not just the serializer | Constraint semantics differ |
| A duplicate message `seq` fails under concurrency | Same |

These live in `tests/test_postgres_guarantees.py` and skip on SQLite.

## Three bugs this found immediately

1. **`vector` had no dimension.** pgvector refuses to build an HNSW index on an
   unconstrained column, so the migration failed with `column does not have dimensions`.
   The field now declares `vector(EMBEDDING_DIMENSIONS)`.

2. **The index was created before the dimension existed.** Migration 0002 built the index
   straight after adding a dimensionless column. The index now lives in migration 0005,
   after 0004 applies the size.

3. **Catching a failed statement does not heal a transaction.** 0002 originally wrapped the
   index in `try/except`; on PostgreSQL the failed statement aborts the whole transaction,
   so every later migration then failed with `current transaction is aborted`. The attempt
   had to be removed, not guarded.

## Deploying without pgvector

The migrations degrade rather than refuse: without the extension the column falls back to
text storage and search scans linearly. That is correct but slow, so install pgvector for
any real deployment — the migration logs a warning when it is missing.

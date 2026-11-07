"""PostgreSQL-specific guarantees — the parts SQLite cannot express.

These skip on SQLite by design. Run them with:

    SALAAR_PG=1 python -m pytest --ds=config.settings.postgres_test

Everything here was unverifiable until the suite could talk to a real server: the vector
column, the HNSW index, and the two constraints that make the ledger and the message log
correct under concurrency.
"""
from __future__ import annotations

import pytest
from django.conf import settings
from django.db import IntegrityError, connection, transaction

from apps.knowledge.models import Chunk, Document

pytestmark = pytest.mark.django_db

needs_postgres = pytest.mark.skipif(
    connection.vendor != "postgresql",
    reason="PostgreSQL-specific; run with --ds=config.settings.postgres_test",
)


# ---------------------------------------------------------------- the vector column
@needs_postgres
def test_the_embedding_column_is_a_real_vector_with_a_dimension():
    """Not a text column pretending. This is what makes `<=>` search possible."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
            "WHERE attrelid = 'knowledge_chunk'::regclass AND attname = 'embedding'"
        )
        row = cursor.fetchone()
    assert row is not None, "the embedding column does not exist"
    declared = row[0]
    assert declared.startswith("vector"), f"expected a vector column, got {declared}"
    assert str(settings.EMBEDDING_DIMENSIONS) in declared, (
        f"the column is {declared} but the configured embedding size is "
        f"{settings.EMBEDDING_DIMENSIONS} — inserts would fail at runtime"
    )
    assert "(" in declared, (
        "the column has no declared dimension, so pgvector cannot index it"
    )


@needs_postgres
def test_pgvector_is_installed():
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        assert cursor.fetchone() is not None, (
            "pgvector is not installed. Dense search would fall back to a linear scan — "
            "correct, but slow. Install it and run migrations again."
        )


@needs_postgres
def test_the_hnsw_index_exists():
    """The index is the whole point of pgvector: without it, search is a table scan."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT indexname FROM pg_indexes "
            "WHERE tablename = 'knowledge_chunk' AND indexdef ILIKE '%hnsw%'"
        )
        names = [r[0] for r in cursor.fetchall()]
    assert names, (
        "no HNSW index on knowledge_chunk — search would scan every row. "
        "Run migration 0005 after setting EMBEDDING_DIMENSIONS."
    )


@needs_postgres
def test_cosine_similarity_orders_by_closeness(user):
    """The operator the retrieval layer depends on, exercised for real."""
    document = Document.objects.create(owner=user, title="d")
    size = settings.EMBEDDING_DIMENSIONS

    def unit(index: int) -> list[float]:
        vector = [0.0] * size
        vector[index] = 1.0
        return vector

    near = Chunk.objects.create(document=document, ordinal=0, text="near",
                                embedding=unit(0))
    far = Chunk.objects.create(document=document, ordinal=1, text="far",
                               embedding=unit(size - 1))
    query = unit(0)

    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id, embedding <=> %s::vector AS distance "
            "FROM knowledge_chunk ORDER BY distance LIMIT 2",
            ["[" + ",".join(str(x) for x in query) + "]"],
        )
        ranked = [row[0] for row in cursor.fetchall()]

    assert ranked == [near.pk, far.pk], (
        f"cosine ordering is wrong: expected the identical vector first, got {ranked}"
    )


# ---------------------------------------------------------------- constraints
@needs_postgres
def test_a_duplicate_email_is_refused_by_the_database(user):
    """Not only by the serializer — two concurrent signups must not both succeed."""
    from apps.accounts.models import User

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            User.objects.create(email=user.email, full_name="twin")


@needs_postgres
def test_message_sequence_is_unique_per_conversation(user):
    """The constraint the transcript ordering relies on."""
    from apps.conversations.models import Conversation, Message

    conversation = Conversation.objects.create(user=user, title="t")
    Message.objects.create(conversation=conversation, role="user", content="a", seq=1)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Message.objects.create(conversation=conversation, role="user", content="b", seq=1)

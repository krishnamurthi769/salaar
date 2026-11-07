"""Build the HNSW index once the embedding column carries its dimension.

pgvector cannot index a `vector` column that has no declared size, and the size is a
setting (EMBEDDING_DIMENSIONS), not something a migration should hard-code. So the column
gains its dimension in 0004 and the index is built here, after it.

Skipped entirely on SQLite and on PostgreSQL without pgvector — a deployment without the
extension still works, it just searches linearly.
"""
from __future__ import annotations

import logging

from django.db import migrations

INDEX_NAME = "knowledge_chunk_embedding_hnsw"
logger = logging.getLogger("salaar.migrations")


def create_index(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        if cursor.fetchone() is None:
            logger.warning("pgvector is not installed; HNSW index skipped.")
            return
        # Confirm the column actually has a dimension before asking pgvector to index it.
        cursor.execute(
            "SELECT atttypmod FROM pg_attribute "
            "WHERE attrelid = 'knowledge_chunk'::regclass AND attname = 'embedding'"
        )
        row = cursor.fetchone()
        if not row or row[0] in (-1, None):
            logger.warning(
                "the embedding column has no declared dimension, so the HNSW index was "
                "skipped. Set EMBEDDING_DIMENSIONS and re-run this migration."
            )
            return
    schema_editor.execute(
        f"CREATE INDEX IF NOT EXISTS {INDEX_NAME} "
        "ON knowledge_chunk USING hnsw (embedding vector_cosine_ops)"
    )
    logger.info("HNSW index on knowledge_chunk.embedding created")


def drop_index(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(f"DROP INDEX IF EXISTS {INDEX_NAME}")


class Migration(migrations.Migration):
    dependencies = [("knowledge", "0004_alter_chunk_embedding")]
    operations = [migrations.RunPython(create_index, drop_index)]

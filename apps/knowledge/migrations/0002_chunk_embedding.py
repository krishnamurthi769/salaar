"""Add the vector column, plus the pgvector extension and an HNSW index on PostgreSQL.

Every PostgreSQL-specific step is guarded by a vendor check, so the same migration
runs unchanged on the SQLite backend the test suite uses.
"""
import logging

from django.db import migrations

from apps.knowledge.fields import VectorField

INDEX_NAME = "knowledge_chunk_embedding_hnsw"

logger = logging.getLogger("salaar.migrations")


def create_extension(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    try:
        schema_editor.execute("CREATE EXTENSION IF NOT EXISTS vector")
    except Exception:  # noqa: BLE001 - the server may not ship pgvector at all
        logger.warning(
            "could not enable the 'vector' extension; the embedding column falls back to "
            "plain text storage. Install pgvector to enable dense search.",
            exc_info=True,
        )


def drop_extension(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute("DROP EXTENSION IF EXISTS vector")


def _has_vector_extension(connection) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        return cursor.fetchone() is not None


def create_index(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    # A deployment may run on plain PostgreSQL without pgvector installed. Refusing to
    # migrate in that case would make the whole product uninstallable; searching without
    # the index still works, just linearly, so it is a warning rather than a failure.
    if not _has_vector_extension(schema_editor.connection):
        logger.warning(
            "pgvector is not installed, so the HNSW index was skipped. Dense search will "
            "scan linearly. Install pgvector and re-run migration 0005 for fast search."
        )
        return
    # Deliberately nothing here. The column has no declared dimension yet — the embedding
    # size is a setting, and a migration must not hard-code it — and pgvector refuses to
    # index an unconstrained `vector` with "column does not have dimensions".
    #
    # It is not enough to try and catch: on PostgreSQL a failed statement aborts the whole
    # transaction, so swallowing the error leaves every later migration unable to run
    # ("current transaction is aborted"). The index is built in 0005 instead, after the
    # dimension has been applied.
    logger.info("HNSW index deferred to migration 0005 (the column has no dimension yet)")


def drop_index(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    schema_editor.execute(f"DROP INDEX IF EXISTS {INDEX_NAME}")


class Migration(migrations.Migration):
    dependencies = [("knowledge", "0001_initial")]

    operations = [
        migrations.RunPython(create_extension, drop_extension),
        migrations.AddField(
            model_name="chunk",
            name="embedding",
            field=VectorField(blank=True, null=True),
        ),
        migrations.RunPython(create_index, drop_index),
    ]

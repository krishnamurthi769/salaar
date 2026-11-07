"""The ingestion pipeline: extract → clean → chunk → embed → store → index.

Every stored chunk keeps its provenance (source, source_date, source_ref) so the
composer can cite it and label freshness, and its `access_scope` so retrieval can
be authorised in the database before any text is returned.
"""
from __future__ import annotations

import hashlib
import logging

from django.db import transaction
from django.utils import timezone

from apps.knowledge.chunking import chunk_text
from apps.knowledge.embeddings import get_embedder
from apps.knowledge.models import Chunk, Document

logger = logging.getLogger("salaar.knowledge")


class IngestionError(RuntimeError):
    """Ingestion could not complete. Carries a message fit to show a person."""


def clean(text: str) -> str:
    """Collapse whitespace and drop the boilerplate lines we never want to embed."""
    lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
    keep = [line for line in lines if line and not line.startswith(("<!--", "//#"))]
    return "\n".join(keep)


def ingest_document(
    *,
    owner,
    title: str,
    text: str,
    source: str = "",
    source_date=None,
    sensitivity: str = Document.Sensitivity.COMPANY_PRIVATE,
    access_scope: str = "company_private",
    max_chars: int | None = None,
    overlap_chars: int | None = None,
    version: int = 1,
    content_hash: str = "",
    external_id: str = "",
    source_name: str = "",
    visibility: str = Document.Visibility.PRIVATE,
    organization=None,
    collection: str = "general",
) -> Document:
    from django.conf import settings
    from apps.organisations.models import default_organization_for

    if organization is None:
        organization = default_organization_for(owner)

    max_chars = max_chars or settings.KNOWLEDGE_CHUNK_MAX_CHARS
    overlap_chars = (
        overlap_chars if overlap_chars is not None
        else settings.KNOWLEDGE_CHUNK_OVERLAP_CHARS
    )

    body = clean(text)
    document = Document.objects.create(
        owner=owner,
        organization=organization,
        title=title,
        source=source,
        source_name=source_name,
        external_id=external_id,
        content_hash=content_hash or hashlib.sha256(body.encode("utf-8")).hexdigest(),
        source_date=source_date,
        version=version,
        sensitivity=sensitivity,
        visibility=visibility,
        status=Document.Status.PROCESSING,
    )

    return _index(document, body, max_chars=max_chars, overlap_chars=overlap_chars,
                  access_scope=access_scope, source_name=source_name,
                  visibility=visibility, version=version)


def create_document(
    *,
    owner,
    title: str,
    text: str,
    source: str = "",
    source_date=None,
    sensitivity: str = Document.Sensitivity.COMPANY_PRIVATE,
    content_hash: str = "",
    external_id: str = "",
    source_name: str = "",
    visibility: str = Document.Visibility.PRIVATE,
    version: int = 1,
    organization=None,
    collection: str = "general",
) -> Document:
    """Store the document now, index it later.

    The upload path calls this and enqueues `process_document`. Everything slow — chunking
    is cheap, embedding is a network call per chunk — happens off the request.
    """
    from apps.organisations.models import default_organization_for

    if organization is None:
        organization = default_organization_for(owner)

    body = clean(text)
    return Document.objects.create(
        owner=owner, organization=organization, title=title, source=source, source_name=source_name,
        external_id=external_id,
        content_hash=content_hash or hashlib.sha256(body.encode("utf-8")).hexdigest(),
        source_date=source_date, version=version, sensitivity=sensitivity,
        visibility=visibility, status=Document.Status.PENDING, pending_text=body,
        collection=collection,
    )


def process_document(document_id) -> Document:
    """Chunk and embed a document that was stored earlier. Safe to retry."""
    from django.conf import settings

    document = Document.objects.get(pk=document_id)
    if document.status is Document.Status.INDEXED:
        return document

    body = document.pending_text
    if not body:
        document.status = Document.Status.FAILED
        document.failure_reason = "The document had no text to index."
        document.save(update_fields=["status", "failure_reason", "updated_at"])
        return document

    document.status = Document.Status.PROCESSING
    document.save(update_fields=["status", "updated_at"])
    try:
        return _index(
            document, body,
            max_chars=settings.KNOWLEDGE_CHUNK_MAX_CHARS,
            overlap_chars=settings.KNOWLEDGE_CHUNK_OVERLAP_CHARS,
            access_scope=document.sensitivity, source_name=document.source_name,
            visibility=document.visibility, version=document.version,
        )
    except IngestionError as exc:
        document.status = Document.Status.FAILED
        document.failure_reason = str(exc)[:300]
        document.save(update_fields=["status", "failure_reason", "updated_at"])
        raise


def _index(document, body: str, *, max_chars, overlap_chars, access_scope,
           source_name, visibility, version) -> Document:
    drafts = chunk_text(body, max_chars=max_chars, overlap_chars=overlap_chars)
    if not drafts:
        document.status = Document.Status.FAILED
        document.failure_reason = "The document had no text to index."
        document.save(update_fields=["status", "failure_reason", "updated_at"])
        return document

    try:
        embedder = get_embedder()
    except Exception as exc:  # noqa: BLE001 - surface the reason, do not leak a 404
        raise IngestionError(
            f"Could not prepare the text for search: {exc}"
        ) from exc
    vectors = embedder.embed([draft.text for draft in drafts])

    with transaction.atomic():
        Chunk.objects.bulk_create([
            Chunk(
                document=document,
                ordinal=draft.ordinal,
                text=draft.text,
                source_ref=document.source or document.title,
                access_scope=access_scope,
                embedding=vector,
                ttl=None,
            )
            for draft, vector in zip(drafts, vectors, strict=True)
        ])
        document.status = Document.Status.INDEXED
        # The body is no longer needed: the chunks are the source of truth now.
        document.pending_text = ""
        document.failure_reason = ""
        document.save(update_fields=["status", "pending_text", "failure_reason", "updated_at"])

    logger.info("ingested", extra={
        "event": "knowledge_ingest", "document_id": str(document.id),
        "chunks": len(drafts), "source": source_name or "upload",
        "visibility": visibility, "version": version,
    })
    return document


def ingest_bytes(*, owner, filename: str, data: bytes, title: str | None = None,
                 source: str = "", source_date=None, **kwargs) -> Document:
    from apps.knowledge.extract import extract_text

    return ingest_document(
        owner=owner,
        title=title or filename,
        text=extract_text(filename, data),
        source=source or filename,
        source_date=source_date or timezone.now(),
        **kwargs,
    )


def check_duplicate_document(organization, content_hash: str) -> Document | None:
    """Detect if a document with identical content hash already exists in this organization."""
    if not organization or not content_hash:
        return None
    return Document.objects.filter(
        organization=organization,
        content_hash=content_hash,
        status=Document.Status.INDEXED,
    ).first()


def retry_failed_document(document_id) -> Document:
    """Recover and re-ingest a document that failed during background processing."""
    document = Document.objects.get(pk=document_id)
    if document.status != Document.Status.FAILED:
        return document

    document.status = Document.Status.PENDING
    document.failure_reason = ""
    document.save(update_fields=["status", "failure_reason", "updated_at"])
    return process_document(document.id)

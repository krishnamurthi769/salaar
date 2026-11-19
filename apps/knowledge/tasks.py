"""Background work for the knowledge layer."""
from __future__ import annotations

import logging

from celery import shared_task

logger = logging.getLogger("salaar.sources")


@shared_task(name="knowledge.refresh_sources", bind=True, max_retries=2)
def refresh_sources(self, names: list[str] | None = None) -> dict:
    """Refresh the configured live sources. Scheduled by Celery beat."""
    from apps.knowledge.sources import refresh_all

    try:
        return refresh_all(names=names)
    except Exception as exc:  # noqa: BLE001 - the schedule must not die
        logger.exception("scheduled refresh failed", extra={"event": "refresh_task_failed"})
        raise self.retry(exc=exc, countdown=300) from exc


@shared_task(name="knowledge.process_document", bind=True, max_retries=3, default_retry_delay=20)
def process_document_task(self, document_id: str) -> dict:
    """Index a document that was stored by the upload request.

    Embedding is one network call per chunk, so a fifty-page PDF is a hundred calls. Doing
    that inside the upload means the request outlives the gateway's patience and the person
    loses the file. Here it runs behind a queue, retries on a transient failure, and leaves
    a status the interface can show.
    """
    from apps.knowledge.ingestion import process_document

    try:
        document = process_document(document_id)
    except Exception as exc:  # noqa: BLE001 - retried, then left FAILED with a reason
        logger.warning("document indexing failed", extra={
            "event": "knowledge_process_failed", "document_id": document_id,
            "error": str(exc)[:120],
        })
        raise self.retry(exc=exc) from exc

    return {"document_id": str(document.id), "status": document.status,
            "chunks": document.chunks.count()}


@shared_task(name="knowledge.keep_attachment", bind=True, max_retries=2, default_retry_delay=20)
def keep_attachment_task(self, attachment_id: str) -> dict:
    """KEEP-FILE-01 (SIGN-31): keep a chat file in its owner's Documents, with their consent, in the background -
    through the one existing path, ``ingest_attachment_to_knowledge`` (de-duplication, private, owner-scoped)."""
    from apps.conversations.models import ConversationAttachment
    from apps.knowledge.knowledge_ingestion import ingest_attachment_to_knowledge

    attachment = ConversationAttachment.objects.get(id=attachment_id)
    result = ingest_attachment_to_knowledge(attachment, mode="conversation_and_knowledge_base")
    return {"persisted": result.persisted, "duplicate": result.duplicate, "reason": result.reason,
            "document_id": str(result.document.id) if result.document else None}

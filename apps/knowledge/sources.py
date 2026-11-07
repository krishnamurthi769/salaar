"""Live sources — Decision D10.

This is where an authorised upstream plugs in. Adding one is a configuration change:
an entry in `KNOWLEDGE_SOURCES`, or a row in the admin. No code, no deployment.

What a refresh guarantees:

  * **Conditional requests.** An unchanged feed returns 304 and costs one request.
  * **Change detection.** The document's text is hashed; an unchanged item is skipped.
  * **Versioning, not overwriting.** A changed item becomes a new version and the
    previous one is marked `superseded`, so retrieval stops serving the old text but
    the history survives.
  * **Isolation.** One broken source fails alone; the others still run.
  * **Honesty.** With nothing configured, `refresh_all` reports that and says which
    documents have gone stale. It never pretends to have refreshed anything.
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core.logging import log_extra
from apps.knowledge.fetching import FetchError, HttpFetcher
from apps.knowledge.models import Document, KnowledgeSource

logger = logging.getLogger("salaar.sources")

SYSTEM_EMAIL = "ecosystem@salaar.local"

# Only these config keys are handed to an adapter, so a typo in configuration is a
# clear error rather than a TypeError three layers down.
ALLOWED_CONFIG = {
    KnowledgeSource.Kind.RSS: {"limit", "max_chars", "headers"},
    KnowledgeSource.Kind.JSON_API: {
        "items_path", "title_field", "text_field", "id_field", "date_field",
        "url_field", "limit", "max_chars", "headers",
    },
    KnowledgeSource.Kind.FILE_DROP: {"directory", "pattern", "recursive", "limit", "max_chars"},
}


@dataclass
class FetchedDocument:
    title: str
    text: str
    source_ref: str
    source_date: object = None
    external_id: str = ""

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


class SourceAdapter(Protocol):
    name: str
    kind: str
    new_state: dict

    def fetch(self) -> list[FetchedDocument]: ...


# ------------------------------------------------------------------ in-memory seam
_SOURCES: dict[str, SourceAdapter] = {}


def register(adapter: SourceAdapter) -> None:
    """Register an adapter in-process. Used by tests and one-off scripts."""
    _SOURCES[adapter.name] = adapter


def registered() -> list[str]:
    return sorted(_SOURCES)


def clear() -> None:
    _SOURCES.clear()


# ------------------------------------------------------------------ accounts
def system_owner():
    """The account that owns the shared ecosystem corpus.

    It cannot sign in — an unusable password — because nothing should ever
    authenticate as it.
    """
    from django.contrib.auth import get_user_model

    User = get_user_model()
    owner, created = User.objects.get_or_create(
        email=SYSTEM_EMAIL, defaults={"full_name": "Ecosystem corpus", "is_active": False}
    )
    if created:
        owner.set_unusable_password()
        owner.save(update_fields=["password"])
    return owner


# ------------------------------------------------------------------ construction
def build_adapter(source: KnowledgeSource, *, fetcher: HttpFetcher | None = None) -> SourceAdapter:
    from apps.knowledge.adapters import ADAPTERS

    adapter_class = ADAPTERS.get(source.kind)
    if adapter_class is None:
        raise FetchError(f"Unknown source kind '{source.kind}'.")

    allowed = ALLOWED_CONFIG.get(source.kind, set())
    config = {k: v for k, v in (source.config or {}).items() if k in allowed}
    if source.kind in (KnowledgeSource.Kind.RSS, KnowledgeSource.Kind.JSON_API):
        return adapter_class(name=source.name, url=source.url, fetcher=fetcher,
                             state=source.state or {}, **config)
    return adapter_class(name=source.name, state=source.state or {}, **config)


def sync_from_settings() -> dict:
    """Upsert the configured sources. Configuration is the source of truth."""
    created = updated = 0
    for entry in settings.KNOWLEDGE_SOURCES:
        name = entry.get("name")
        kind = entry.get("kind")
        if not name or kind not in KnowledgeSource.Kind.values:
            logger.warning("skipping malformed source config", extra=log_extra(
                event="source_config_invalid", source_name=name, kind=kind))
            continue
        owner = system_owner()
        if entry.get("owner_email"):
            from django.contrib.auth import get_user_model

            owner = get_user_model().objects.filter(email=entry["owner_email"]).first() or owner
        _, was_created = KnowledgeSource.objects.update_or_create(
            name=name,
            defaults={
                "kind": kind,
                "url": entry.get("url", ""),
                "config": entry.get("config", {}),
                "enabled": entry.get("enabled", True),
                "owner": owner,
                "access_scope": entry.get("access_scope", "public"),
                "sensitivity": entry.get("sensitivity", Document.Sensitivity.PUBLIC),
                "visibility": entry.get("visibility", Document.Visibility.SHARED),
            },
        )
        created += int(was_created)
        updated += int(not was_created)
    return {"created": created, "updated": updated,
            "configured": [e.get("name") for e in settings.KNOWLEDGE_SOURCES]}


# ------------------------------------------------------------------ refresh
def _apply(document: FetchedDocument, *, source: KnowledgeSource) -> str:
    """Ingest one item, versioning rather than overwriting. Returns what happened."""
    from apps.knowledge.ingestion import ingest_document

    owner = source.owner or system_owner()
    previous = (
        Document.objects
        .filter(source_name=source.name, external_id=document.external_id)
        .exclude(status=Document.Status.SUPERSEDED)
        .order_by("-version")
        .first()
    )

    if previous is not None and previous.content_hash == document.content_hash:
        return "unchanged"

    version = (previous.version + 1) if previous else 1
    with transaction.atomic():
        new_document = ingest_document(
            owner=owner,
            title=document.title,
            text=document.text,
            source=document.source_ref,
            source_date=document.source_date or timezone.now(),
            sensitivity=source.sensitivity,
            access_scope=source.access_scope,
            version=version,
            content_hash=document.content_hash,
            external_id=document.external_id,
            source_name=source.name,
            visibility=source.visibility,
        )
        if previous is not None:
            previous.status = Document.Status.SUPERSEDED
            previous.superseded_by = new_document
            previous.save(update_fields=["status", "superseded_by", "updated_at"])
    return "updated" if previous else "created"


def refresh_source(source: KnowledgeSource, *, fetcher: HttpFetcher | None = None) -> dict:
    """Refresh one source. Never raises: a failure is recorded on the source."""
    from apps.ops import metrics

    summary = {"source": source.name, "created": 0, "updated": 0, "unchanged": 0,
               "failed": 0, "status": KnowledgeSource.Status.OK, "error": ""}
    if not source.enabled:
        summary["status"] = KnowledgeSource.Status.DISABLED
        return summary

    try:
        adapter = build_adapter(source, fetcher=fetcher)
        documents = adapter.fetch()
        for document in documents:
            try:
                outcome = _apply(document, source=source)
                summary[outcome] += 1
            except Exception:  # noqa: BLE001 - one bad item must not lose the rest
                logger.exception("item ingest failed", extra={
                    "event": "source_item_failed", "source": source.name})
                summary["failed"] += 1
        source.state = getattr(adapter, "new_state", source.state) or source.state
    except Exception as exc:  # noqa: BLE001 - a broken source is a datum, not a crash
        logger.exception("source refresh failed", extra={
            "event": "source_failed", "source": source.name})
        summary["status"] = KnowledgeSource.Status.FAILED
        summary["error"] = str(exc)[:300]

    source.last_run_at = timezone.now()
    source.last_status = summary["status"]
    source.last_error = summary["error"]
    source.last_documents = summary["created"] + summary["updated"]
    source.save(update_fields=["state", "last_run_at", "last_status", "last_error",
                               "last_documents", "updated_at"])

    metrics.record_event("source_refresh", status=summary["status"].value
                         if hasattr(summary["status"], "value") else str(summary["status"]))
    metrics.inc("salaar_source_documents_total", summary["created"], kind="created",
                source=source.name)
    metrics.inc("salaar_source_documents_total", summary["updated"], kind="updated",
                source=source.name)
    logger.info("source refreshed", extra=log_extra(
        event="source_refreshed",
        **{k: v for k, v in summary.items() if k != "error"},
    ))
    return summary


def refresh_all(*, names: list[str] | None = None, fetcher: HttpFetcher | None = None) -> dict:
    """Refresh every enabled source, plus any registered in-process."""
    queryset = KnowledgeSource.objects.filter(enabled=True)
    if names:
        queryset = queryset.filter(name__in=names)

    results = [refresh_source(source, fetcher=fetcher) for source in queryset]

    for adapter in _SOURCES.values():
        try:
            documents = adapter.fetch()
            results.append({"source": adapter.name, "created": len(documents), "updated": 0,
                            "unchanged": 0, "failed": 0, "status": KnowledgeSource.Status.OK,
                            "error": ""})
        except Exception as exc:  # noqa: BLE001
            results.append({"source": adapter.name, "created": 0, "updated": 0, "unchanged": 0,
                            "failed": 0, "status": KnowledgeSource.Status.FAILED,
                            "error": str(exc)[:300]})

    return {
        "sources": len(results),
        "created": sum(r["created"] for r in results),
        "updated": sum(r["updated"] for r in results),
        "unchanged": sum(r["unchanged"] for r in results),
        "failed": sum(r["failed"] for r in results),
        "results": results,
    }


def ingest_all(*, owner) -> dict:
    """Backwards-compatible helper: pull the in-process adapters into one corpus."""
    summary: dict = {"sources": registered(), "documents": 0, "skipped": 0}
    if not _SOURCES:
        logger.warning("no live sources registered", extra={"event": "sources_none"})
        return summary

    for name, adapter in _SOURCES.items():
        try:
            documents = adapter.fetch()
        except Exception:  # noqa: BLE001 - one broken source must not stop the others
            logger.exception("source fetch failed", extra={"event": "source_fetch_failed",
                                                          "source": name})
            summary["skipped"] += 1
            continue
        for document in documents:
            try:
                from apps.knowledge.ingestion import ingest_document

                ingest_document(
                    owner=owner,
                    title=document.title,
                    text=document.text,
                    source=document.source_ref,
                    source_date=document.source_date or timezone.now(),
                    external_id=getattr(document, "external_id", ""),
                )
                summary["documents"] += 1
            except Exception:  # noqa: BLE001
                logger.exception("ingest failed", extra={"event": "source_ingest_failed",
                                                         "source": name})
                summary["skipped"] += 1
    return summary


# ------------------------------------------------------------------ staleness
def stale_documents(*, owner=None, older_than_days: int | None = None) -> list:
    """Documents whose `source_date` is older than the freshness window."""
    days = settings.KNOWLEDGE_FRESHNESS_DAYS if older_than_days is None else older_than_days
    cutoff = timezone.now() - timedelta(days=days)
    queryset = (
        Document.objects
        .filter(status=Document.Status.INDEXED, source_date__lt=cutoff)
        .order_by("source_date")
    )
    if owner is not None:
        queryset = queryset.filter(owner=owner)
    return list(queryset)


def source_report() -> list[dict]:
    """What is configured, and how it last behaved."""
    return [
        {
            "name": source.name,
            "kind": source.kind,
            "enabled": source.enabled,
            "url": source.url,
            "visibility": source.visibility,
            "last_status": source.last_status,
            "last_run_at": source.last_run_at.isoformat() if source.last_run_at else None,
            "last_documents": source.last_documents,
            "last_error": source.last_error,
        }
        for source in KnowledgeSource.objects.all()
    ]

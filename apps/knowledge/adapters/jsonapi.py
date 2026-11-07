"""A generic JSON API.

Configured by a small mapping rather than written per source, so adding an
authorised endpoint is a settings change.
"""
from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

from apps.knowledge.adapters.text import html_to_text, truncate
from apps.knowledge.fetching import FetchError, HttpFetcher

logger = logging.getLogger("salaar.sources")


def dig(payload, path: str):
    """Follow a dotted path, tolerating missing keys. `a.b.0.c` indexes lists."""
    if not path:
        return payload
    current = payload
    for part in path.split("."):
        if isinstance(current, list):
            try:
                current = current[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(current, dict):
            current = current.get(part)
        else:
            return None
        if current is None:
            return None
    return current


def _parse_date(value) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(text, fmt)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


class JsonApiAdapter:
    kind = "json_api"

    def __init__(self, *, name: str, url: str, items_path: str = "items",
                 title_field: str = "title", text_field: str = "body",
                 id_field: str = "id", date_field: str = "published_at",
                 url_field: str = "", limit: int = 25, max_chars: int = 4000,
                 headers: dict | None = None, fetcher: HttpFetcher | None = None,
                 state: dict | None = None) -> None:
        self.name = name
        self.url = url
        self.items_path = items_path
        self.title_field = title_field
        self.text_field = text_field
        self.id_field = id_field
        self.date_field = date_field
        self.url_field = url_field
        self.limit = limit
        self.max_chars = max_chars
        self.headers = headers or {}
        self.fetcher = fetcher or HttpFetcher()
        self.state = state or {}
        self.new_state: dict = {}

    def fetch(self):
        from apps.knowledge.sources import FetchedDocument

        result = self.fetcher.get(
            self.url,
            etag=self.state.get("etag", ""),
            last_modified=self.state.get("last_modified", ""),
            headers={"Accept": "application/json", **self.headers},
        )
        self.new_state = {
            "etag": result.etag or self.state.get("etag", ""),
            "last_modified": result.last_modified or self.state.get("last_modified", ""),
            "content_hash": result.content_hash or self.state.get("content_hash", ""),
        }
        if result.not_modified:
            return []

        try:
            payload = json.loads(result.text or "{}")
        except json.JSONDecodeError as exc:
            raise FetchError(f"{self.url} did not return JSON: {exc}") from exc

        items = dig(payload, self.items_path)
        if not isinstance(items, list):
            raise FetchError(
                f"{self.url}: '{self.items_path}' is not a list of items."
            )

        documents: list[FetchedDocument] = []
        for item in items[: self.limit]:
            if not isinstance(item, dict):
                continue
            title = str(dig(item, self.title_field) or "").strip()
            raw_text = str(dig(item, self.text_field) or "")
            text = truncate(html_to_text(raw_text), self.max_chars)
            if not title or not text:
                continue
            external = str(dig(item, self.id_field) or title)
            link = str(dig(item, self.url_field) or "") if self.url_field else ""
            documents.append(FetchedDocument(
                title=truncate(title, 280),
                text=f"{title}\n\n{text}",
                source_ref=link or f"{self.name}:{external}",
                source_date=_parse_date(dig(item, self.date_field)),
                external_id=external,
            ))
        logger.info("api fetched", extra={"event": "source_fetched", "source": self.name,
                                          "documents": len(documents)})
        return documents

"""RSS 2.0 and Atom.

Feeds are how most ecosystem news, funding announcements and policy updates arrive,
so this is the adapter most sources will use.
"""
from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime

from apps.knowledge.adapters.text import html_to_text, truncate
from apps.knowledge.fetching import FetchError, HttpFetcher

logger = logging.getLogger("salaar.sources")

NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "content": "http://purl.org/rss/1.0/modules/content/",
    "dc": "http://purl.org/dc/elements/1.1/",
}


@dataclass
class FeedItem:
    title: str
    link: str
    published: datetime | None
    text: str


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    cleaned = value.strip()
    for fmt in ("%a, %d %b %Y %H:%M:%S %z", "%a, %d %b %Y %H:%M:%S %Z",
                "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(cleaned, fmt)
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
        except ValueError:
            continue
    try:  # RFC 3339 with fractional seconds, which strptime will not take
        return datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
    except ValueError:
        return None


def _text_of(element) -> str:
    if element is None or element.text is None:
        return ""
    return element.text


def parse_feed(body: bytes) -> list[FeedItem]:
    """Parse an RSS or Atom document. Raises FetchError if it is neither."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        head = body[:400].decode("utf-8", errors="replace").lstrip().lower()
        if head.startswith("<!doctype html") or head.startswith("<html") or "<html" in head:
            raise FetchError(
                "That URL returned a web page, not a feed. Point it at the feed itself — "
                "usually a URL ending in .xml, /feed, /rss or /atom. On most sites you can "
                "find it by viewing the page source and searching for 'application/rss'."
            ) from exc
        if not body.strip():
            raise FetchError("That URL returned nothing.") from exc
        raise FetchError(
            f"That URL is not well-formed XML ({exc}). If it is a feed, check it loads in "
            "a browser."
        ) from exc

    tag = root.tag.lower()
    items: list[FeedItem] = []

    if tag.endswith("feed"):  # Atom
        for entry in root.findall("atom:entry", NS):
            link = ""
            for candidate in entry.findall("atom:link", NS):
                if candidate.get("rel", "alternate") == "alternate":
                    link = candidate.get("href", "")
                    break
            content = entry.find("atom:content", NS)
            summary = entry.find("atom:summary", NS)
            items.append(FeedItem(
                title=_text_of(entry.find("atom:title", NS)).strip(),
                link=link,
                published=_parse_date(
                    _text_of(entry.find("atom:published", NS))
                    or _text_of(entry.find("atom:updated", NS))
                ),
                text=html_to_text(
                    (content.text if content is not None and content.text else "")
                    or _text_of(summary)
                ),
            ))
        return items

    channel = root.find("channel")
    if channel is None:
        channel = root
    for item in channel.findall("item"):
        body_parts = [
            _text_of(item.find("content:encoded", NS)),
            _text_of(item.find("description")),
        ]
        items.append(FeedItem(
            title=_text_of(item.find("title")).strip(),
            link=_text_of(item.find("link")).strip(),
            published=_parse_date(
                _text_of(item.find("pubDate"))
                or _text_of(item.find("dc:date", NS))
            ),
            text=html_to_text("\n\n".join(part for part in body_parts if part)),
        ))
    return items


class RSSAdapter:
    """Fetch a feed and turn each item into a document."""

    kind = "rss"

    def __init__(self, *, name: str, url: str, fetcher: HttpFetcher | None = None,
                 limit: int = 25, max_chars: int = 4000, headers: dict | None = None,
                 state: dict | None = None) -> None:
        self.name = name
        self.url = url
        self.fetcher = fetcher or HttpFetcher()
        self.limit = limit
        self.max_chars = max_chars
        self.headers = headers or {}
        self.state = state or {}
        # Filled by `fetch()` so the caller can persist conditional-request state.
        self.new_state: dict = {}

    def fetch(self):
        from apps.knowledge.sources import FetchedDocument

        result = self.fetcher.get(
            self.url,
            etag=self.state.get("etag", ""),
            last_modified=self.state.get("last_modified", ""),
            headers=self.headers,
        )
        self.new_state = {
            "etag": result.etag or self.state.get("etag", ""),
            "last_modified": result.last_modified or self.state.get("last_modified", ""),
            "content_hash": result.content_hash or self.state.get("content_hash", ""),
        }

        if result.not_modified:
            logger.info("feed unchanged", extra={"event": "source_not_modified",
                                                 "source": self.name})
            return []

        documents: list[FetchedDocument] = []
        for item in parse_feed(result.body)[: self.limit]:
            if not item.title or not item.text:
                continue
            body = truncate(item.text, self.max_chars)
            documents.append(FetchedDocument(
                title=truncate(item.title, 280),
                text=f"{item.title}\n\n{body}",
                source_ref=item.link or f"{self.url}#{item.title}",
                source_date=item.published,
                external_id=item.link or item.title,
            ))
        logger.info("feed fetched", extra={"event": "source_fetched", "source": self.name,
                                           "documents": len(documents)})
        return documents

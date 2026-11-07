"""A directory of files.

For licensed data dumps and anything a partner delivers as a file rather than an
API. Works against a mounted volume or an object-store sync directory.
"""
from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path

from apps.knowledge.adapters.text import truncate
from apps.knowledge.extract import UnsupportedDocumentType, extract_text

logger = logging.getLogger("salaar.sources")


class FileDropAdapter:
    kind = "file_drop"

    def __init__(self, *, name: str, directory: str, pattern: str = "*",
                 recursive: bool = False, limit: int = 200, max_chars: int = 20000,
                 state: dict | None = None) -> None:
        self.name = name
        self.directory = Path(directory)
        self.pattern = pattern
        self.recursive = recursive
        self.limit = limit
        self.max_chars = max_chars
        self.state = state or {}
        self.new_state: dict = {}

    def fetch(self):
        from apps.knowledge.sources import FetchedDocument

        if not self.directory.exists():
            logger.warning("file drop missing", extra={"event": "source_missing_dir",
                                                       "source": self.name})
            return []

        globber = self.directory.rglob if self.recursive else self.directory.glob
        paths = sorted(p for p in globber(self.pattern) if p.is_file())[: self.limit]

        documents: list[FetchedDocument] = []
        seen: dict[str, str] = {}
        for path in paths:
            try:
                data = path.read_bytes()
            except OSError:
                logger.warning("file unreadable", extra={"event": "source_file_unreadable",
                                                         "path": str(path)})
                continue
            try:
                text = extract_text(path.name, data)
            except UnsupportedDocumentType:
                continue
            if not text:
                continue
            import hashlib

            digest = hashlib.sha256(data).hexdigest()
            seen[str(path)] = digest
            if self.state.get(str(path)) == digest:
                continue  # unchanged since the last run
            modified = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
            documents.append(FetchedDocument(
                title=path.stem.replace("_", " ").replace("-", " ").title(),
                text=truncate(text, self.max_chars),
                source_ref=str(path),
                source_date=modified,
                external_id=str(path),
            ))

        self.new_state = seen
        logger.info("file drop scanned", extra={"event": "source_fetched",
                                                "source": self.name,
                                                "documents": len(documents)})
        return documents

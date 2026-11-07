"""Low-level search primitives: vector similarity and keyword search.

Two backends implement the same interface. PostgreSQL uses pgvector's `<=>`
operator so the ANN index does the work; other backends fall back to an exact
cosine scan.

Authorization is part of the query in both — it is never applied afterwards. Two
rules are enforced here rather than trusted to the caller:

  * only `indexed` documents are searchable, so a failed or superseded version
    cannot come back;
  * a chunk is reachable if it belongs to the caller, **or** if its document is
    marked shared (the ecosystem corpus).
"""
from __future__ import annotations

import json
import logging
import math
import re

from django.db import connection
from django.db.models import Q

logger = logging.getLogger("salaar.knowledge")

_TOKEN = re.compile(r"[a-z0-9]+")

# The one place the authorization predicate is written for the SQL backends.
AUTH_SQL = "(d.owner_id = %s OR d.visibility = 'shared') AND d.status = 'indexed'"


def authorisation_q(owner_id):
    """The ORM equivalent of AUTH_SQL. Used by every non-Postgres path."""
    from apps.knowledge.models import Document

    return Q(document__owner_id=owner_id) | Q(document__visibility=Document.Visibility.SHARED)


def searchable(queryset):
    from apps.knowledge.models import Document

    return queryset.filter(document__status=Document.Status.INDEXED)


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


class PgVectorIndex:
    """ANN search backed by pgvector."""

    def search(self, query_vector: list[float], *, owner_id, scopes, limit: int) -> list[tuple]:
        if not query_vector:
            return []
        vector = json.dumps([float(x) for x in query_vector])
        sql = f"""
            SELECT c.id, 1 - (c.embedding <=> %s::vector) AS score
            FROM knowledge_chunk c
            JOIN knowledge_document d ON d.id = c.document_id
            WHERE {AUTH_SQL}
              AND c.access_scope = ANY(%s)
              AND c.embedding IS NOT NULL
            ORDER BY c.embedding <=> %s::vector
            LIMIT %s
        """
        with connection.cursor() as cursor:
            cursor.execute(sql, [vector, owner_id, list(scopes), vector, limit])
            return [(row[0], float(row[1])) for row in cursor.fetchall()]


class PythonVectorIndex:
    """Exact cosine scan for backends without a vector extension (the test suite)."""

    def __init__(self, queryset_factory) -> None:
        self.queryset_factory = queryset_factory

    def search(self, query_vector: list[float], *, owner_id, scopes, limit: int) -> list[tuple]:
        if not query_vector:
            return []
        rows = list(
            searchable(self.queryset_factory(owner_id, scopes))
            .exclude(embedding__isnull=True)
            .values_list("id", "embedding")
        )
        scored = [(cid, cosine(query_vector, vector)) for cid, vector in rows if vector]
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:limit]


def _chunk_queryset(owner_id, scopes):
    from apps.knowledge.models import Chunk

    return Chunk.objects.filter(authorisation_q(owner_id), access_scope__in=list(scopes))


def get_vector_index():
    if connection.vendor == "postgresql":
        return PgVectorIndex()
    return PythonVectorIndex(_chunk_queryset)


def _terms(query: str) -> list[str]:
    return _TOKEN.findall(query.lower())


class PgKeywordIndex:
    """PostgreSQL full-text search."""

    def search(self, query: str, *, owner_id, scopes, limit: int) -> list[tuple]:
        sql = f"""
            SELECT c.id,
                   ts_rank(to_tsvector('english', c.text),
                           plainto_tsquery('english', %s)) AS score
            FROM knowledge_chunk c
            JOIN knowledge_document d ON d.id = c.document_id
            WHERE {AUTH_SQL}
              AND c.access_scope = ANY(%s)
              AND to_tsvector('english', c.text) @@ plainto_tsquery('english', %s)
            ORDER BY score DESC
            LIMIT %s
        """
        with connection.cursor() as cursor:
            cursor.execute(sql, [query, owner_id, list(scopes), query, limit])
            return [(row[0], float(row[1])) for row in cursor.fetchall()]


class PythonKeywordIndex:
    """Term-overlap keyword search for non-Postgres backends."""

    def __init__(self, queryset_factory) -> None:
        self.queryset_factory = queryset_factory

    def search(self, query: str, *, owner_id, scopes, limit: int) -> list[tuple]:
        terms = set(_terms(query))
        if not terms:
            return []
        scored: list[tuple] = []
        rows = searchable(self.queryset_factory(owner_id, scopes)).values_list("id", "text")
        for chunk_id, text in rows:
            overlap = terms & set(_terms(text))
            if overlap:
                scored.append((chunk_id, len(overlap) / len(terms)))
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:limit]


def get_keyword_index():
    if connection.vendor == "postgresql":
        return PgKeywordIndex()
    return PythonKeywordIndex(_chunk_queryset)

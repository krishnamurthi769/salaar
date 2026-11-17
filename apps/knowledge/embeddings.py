"""Embedding providers.

`FakeEmbedder` is deterministic and semantic enough to make retrieval tests
meaningful: it hashes tokens into a fixed-width vector, so a query that shares
vocabulary with a passage scores higher than one that does not.
"""
from __future__ import annotations

import hashlib
import math
import re
from abc import ABC, abstractmethod

import httpx
from django.conf import settings

from apps.llm.errors import ProviderUnavailable
from apps.llm.providers.http import translate_http_error
from apps.llm.retry import call_with_retries

_TOKEN = re.compile(r"[a-z0-9]+")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


def _l2_normalise(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(v * v for v in vector))
    if norm == 0:
        return vector
    return [v / norm for v in vector]


class EmbeddingProvider(ABC):
    name = "base"

    def __init__(self, dimension: int) -> None:
        self.dimension = dimension

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one vector per input text, in order."""


class FakeEmbedder(EmbeddingProvider):
    """Deterministic hashing embedder. No network, no cost, stable across runs."""

    name = "fake"

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text in texts:
            vector = [0.0] * self.dimension
            tokens = _tokens(text)
            for token in tokens:
                digest = hashlib.blake2b(token.encode(), digest_size=8).digest()
                index = int.from_bytes(digest, "big") % self.dimension
                vector[index] += 1.0
            # Bigrams add a little word-order sensitivity.
            for a, b in zip(tokens, tokens[1:], strict=False):
                digest = hashlib.blake2b(f"{a}_{b}".encode(), digest_size=8).digest()
                index = int.from_bytes(digest, "big") % self.dimension
                vector[index] += 0.5
            out.append(_l2_normalise(vector))
        return out


class OpenAIEmbedder(EmbeddingProvider):
    """OpenAI-compatible embeddings endpoint."""

    name = "openai"

    def __init__(self, *, api_key: str, base_url: str, model: str, dimension: int,
                 timeout: float = 30.0, max_retries: int = 3,
                 transport: httpx.BaseTransport | None = None) -> None:
        super().__init__(dimension)
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.max_retries = max_retries
        self._transport = transport

    def _batch(self, texts: list[str]) -> list[list[float]]:
        def attempt() -> dict:
            try:
                with httpx.Client(timeout=self.timeout, transport=self._transport) as client:
                    response = client.post(
                        f"{self.base_url}/embeddings",
                        json={"model": self.model, "input": texts},
                        headers={"Authorization": f"Bearer {self.api_key}"},
                    )
                    response.raise_for_status()
                    return response.json()
            except Exception as exc:  # noqa: BLE001
                raise translate_http_error(exc, "openai-embeddings") from exc

        payload = call_with_retries(attempt, attempts=self.max_retries)
        data = sorted(payload.get("data", []), key=lambda item: item.get("index", 0))
        return [item["embedding"] for item in data]

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not self.api_key:
            raise ProviderUnavailable("No API key configured for embeddings.")
        batch_size = settings.EMBEDDING_BATCH_SIZE
        vectors: list[list[float]] = []
        for start in range(0, len(texts), batch_size):
            vectors.extend(self._batch(texts[start : start + batch_size]))
        return vectors


_FAKE: FakeEmbedder | None = None


def _fake() -> FakeEmbedder:
    global _FAKE
    if _FAKE is None:
        _FAKE = FakeEmbedder(settings.EMBEDDING_DIMENSIONS)
    return _FAKE


#: Providers that serve chat but no embeddings endpoint. Pointing EMBEDDING_PROVIDER at
#: one of these produces a 404 on every request, so refuse it here and say what to do.
NO_EMBEDDINGS_API = {"sarvam", "anthropic"}


def get_embedder() -> EmbeddingProvider:
    """Resolve the configured embedder, falling back to the fake one when allowed."""
    provider = settings.EMBEDDING_PROVIDER
    if provider in NO_EMBEDDINGS_API:
        raise ProviderUnavailable(
            f"'{provider}' has no embeddings endpoint, so it cannot be used for retrieval. "
            f"Point EMBEDDING_PROVIDER at a provider that serves embeddings: openai, with an "
            f"embeddings-only OPENAI_API_KEY."
        )
    config = settings.LLM_PROVIDERS.get(provider, {})
    if provider == "fake" or not config.get("api_key"):
        if provider != "fake" and not settings.LLM_ALLOW_FAKE_FALLBACK:
            raise ProviderUnavailable(f"Embedding provider '{provider}' has no credentials.")
        return _fake()
    return OpenAIEmbedder(
        api_key=config["api_key"],
        base_url=config.get("base_url", ""),
        model=settings.EMBEDDING_MODEL,
        dimension=settings.EMBEDDING_DIMENSIONS,
    )

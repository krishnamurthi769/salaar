"""Shared HTTP plumbing for real providers.

Retries, timeouts, circuit breaking and error translation all live here so each
concrete provider only has to describe its request and response shapes.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from typing import Any

import httpx

from apps.llm.base import LLMProvider
from apps.llm.breaker import CircuitBreaker
from apps.llm.errors import (  # noqa: F401
    CircuitOpen,
    ProviderAuthError,
    ProviderBadRequest,
    ProviderBadResponse,
    ProviderTimeout,
    ProviderUnavailable,
)
from apps.llm.retry import call_with_retries

logger = logging.getLogger("salaar.llm")


def _provider_said(exc: httpx.HTTPStatusError, limit: int = 300) -> str:
    """The provider's own explanation of a rejection, trimmed.

    A 400 that says only "rejected the request (400)" is unactionable: it names the status
    and hides the reason. The body is where the provider says *which field* was wrong —
    "Speaker 'anushka' is not compatible with model bulbul:v3" is the difference between a
    five-minute fix and an afternoon of guessing. So keep it.
    """
    try:
        body = exc.response.text or ""
    except Exception:  # noqa: BLE001 - a body we cannot read must not mask the error
        return ""
    body = " ".join(body.split())
    if not body:
        return ""
    return f" It said: {body[:limit]}{'…' if len(body) > limit else ''}"


def translate_http_error(exc: Exception, provider: str) -> Exception:
    """Map an httpx failure onto a typed LLMError."""
    if isinstance(exc, httpx.TimeoutException):
        return ProviderTimeout(f"{provider} timed out.")
    if isinstance(exc, httpx.TransportError):
        return ProviderUnavailable(f"{provider} is unreachable.")
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        said = _provider_said(exc)
        if status in (401, 403):
            return ProviderAuthError(f"{provider} rejected our credentials ({status}).{said}")
        if status in (400, 404, 422):
            return ProviderBadRequest(f"{provider} rejected the request ({status}).{said}")
        return ProviderUnavailable(f"{provider} returned {status}.{said}")
    if isinstance(exc, json.JSONDecodeError):
        # A 200 with a body that is not JSON: a proxy error page, a captive portal, or a
        # truncated response. Left untranslated, the user sees "Expecting value: line 1
        # column 1", which reads like a bug in our code and says nothing actionable.
        return ProviderBadResponse(
            f"{provider} returned a response that was not JSON. "
            "Check the base URL and any proxy in front of it."
        )
    return exc  # pragma: no cover


class HTTPProvider(LLMProvider):
    """Base class for providers that speak HTTP + JSON."""

    name = "http"

    @staticmethod
    def label_for(base_url: str) -> str:
        """The provider's real name, from the host it points at."""
        lowered = base_url.lower()
        for label in ("sarvam", "openai", "anthropic", "groq", "together", "ollama"):
            if label in lowered:
                return label
        return "provider"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        timeout: float = 30.0,
        max_retries: int = 3,
        breaker: CircuitBreaker | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__()
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.breaker = breaker or CircuitBreaker()
        self._transport = transport  # injectable for tests
        # Say who we are actually talking to. A provider class called
        # `OpenAICompatibleProvider` pointed at api.sarvam.ai reported
        # "openai rejected the request", which sent a debugging session in the wrong
        # direction for two rounds.
        self.name = self.label_for(self.base_url)

    # -- helpers -----------------------------------------------------------
    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=self.timeout, transport=self._transport)

    def headers(self) -> dict[str, str]:
        raise NotImplementedError

    def _guard(self) -> None:
        # Before anything else: without a key the request cannot succeed, and reporting
        # "unreachable" sends the reader to debug their network instead of their .env.
        if not self.api_key:
            raise ProviderAuthError(
                f"{self.name} has no API key. Set the provider key in .env "
                f"(see .env.example) and restart."
            )
        if not self.breaker.allow(self.name):
            raise CircuitOpen(f"{self.name} is resting after repeated failures.")

    def post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        self._guard()

        def attempt() -> dict[str, Any]:
            try:
                with self._client() as client:
                    response = client.post(
                        f"{self.base_url}{path}", json=payload, headers=self.headers()
                    )
                    response.raise_for_status()
                    return response.json()
            except Exception as exc:  # noqa: BLE001 - translated below
                raise translate_http_error(exc, self.name) from exc

        try:
            result = call_with_retries(attempt, attempts=self.max_retries)
        except Exception:
            self.breaker.record_failure(self.name)
            raise
        self.breaker.record_success(self.name)
        return result

    def post_sse(self, path: str, payload: dict[str, Any]) -> Iterator[dict[str, Any]]:
        """POST and yield each `data:` JSON object from the server-sent-event stream."""
        self._guard()
        try:
            with self._client() as client:
                with client.stream(
                    "POST", f"{self.base_url}{path}", json=payload, headers=self.headers()
                ) as response:
                    response.raise_for_status()
                    for line in response.iter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data = line[len("data:") :].strip()
                        if data == "[DONE]":
                            return
                        if data:
                            yield json.loads(data)
        except Exception as exc:  # noqa: BLE001
            self.breaker.record_failure(self.name)
            raise translate_http_error(exc, self.name) from exc
        self.breaker.record_success(self.name)

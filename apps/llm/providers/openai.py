"""OpenAI-compatible Chat Completions provider.

The same class backs any OpenAI-compatible endpoint (including Sarvam AI) by
changing `base_url` and the model names in settings.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from typing import Any

from apps.llm.errors import ProviderBadRequest
from apps.llm.providers.http import HTTPProvider
from apps.llm.types import ChatMessage, Completion, Usage

logger = logging.getLogger("salaar.llm")


class OpenAICompatibleProvider(HTTPProvider):
    name = "openai"

    # -- DEF-CC-018b (SIGN-16): the token counts a stream reports in its final `usage` event ----------------------
    # Kept PER THREAD: providers are cached once per process (registry.get_provider) and gunicorn serves requests on
    # several threads, so a plain field on this shared object could hand one request's count to another. The router
    # reads it after a stream completes, in the same thread that iterated the stream.
    def _stream_usage_local(self) -> threading.local:
        local = self.__dict__.get("_stream_usage_state")
        if local is None:
            local = self.__dict__.setdefault("_stream_usage_state", threading.local())
        return local

    @property
    def last_stream_usage(self) -> Usage | None:
        return getattr(self._stream_usage_local(), "usage", None)

    @last_stream_usage.setter
    def last_stream_usage(self, value: Usage | None) -> None:
        self._stream_usage_local().usage = value

    def headers(self) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        if self.api_key:
            headers["api-subscription-key"] = self.api_key
        return headers

    def _payload(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float,
        max_tokens: int,
        stream: bool,
        json_schema: dict[str, Any] | None,
        reasoning_effort: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [m.to_dict() for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream,
        }
        if reasoning_effort is not None:
            # Sarvam's V1 endpoint turns thinking ON by default, so "off" has to be sent
            # explicitly as a null. Reasoning tokens bill against max_tokens, which is
            # how a specialist asking for JSON ends up with prose and no budget left.
            payload["reasoning_effort"] = None if reasoning_effort in ("off", "none", "") \
                else reasoning_effort
        if json_schema is not None:
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "response", "schema": json_schema, "strict": False},
            }
        if stream:
            payload["stream_options"] = {"include_usage": True}
        return payload

    @staticmethod
    def _usage(raw: dict[str, Any]) -> Usage:
        usage = raw.get("usage") or {}
        return Usage(
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
        )

    def complete(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        json_schema: dict[str, Any] | None = None,
        reasoning_effort: str | None = None,
        timeout: float | None = None,
    ) -> Completion:
        self.calls += 1
        payload = self._payload(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=False,
            json_schema=json_schema,
            reasoning_effort=reasoning_effort,
        )
        try:
            raw = self.post_json("/chat/completions", payload)
        except ProviderBadRequest:
            # Some OpenAI-compatible endpoints are streaming-only and reject
            # `stream: false` outright — Sarvam's V1 is one. Rather than fail a call the
            # caller made in good faith, collect the stream and return the same shape.
            # If the stream also fails, the original error is the more useful one, so it
            # is re-raised from here.
            logger.info("non-streaming rejected; collecting the stream instead",
                        extra={"event": "llm_stream_fallback", "provider": self.name})
            text = "".join(self.stream(
                messages, model=model, temperature=temperature,
                max_tokens=max_tokens, reasoning_effort=reasoning_effort, timeout=timeout,
            ))
            return Completion(
                text=text,
                provider=self.name,
                model=model,
                # DEF-CC-018b: the counts the collected stream reported, if it reported any.
                usage=self.last_stream_usage or Usage(input_tokens=0, output_tokens=0),
                finish_reason="stop",
            )
        choice = (raw.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        text = message.get("content") or ""
        reasoning = message.get("reasoning_content") or ""
        if not text and reasoning:
            # A hybrid-reasoning model spent its budget thinking and returned nothing
            # else. Showing the thinking beats showing an empty answer, and the caller
            # can tell the difference because `reasoning` is set.
            text = reasoning
        return Completion(
            text=text,
            provider=self.name,
            model=raw.get("model", model),
            usage=self._usage(raw),
            finish_reason=choice.get("finish_reason", "stop"),
            reasoning=reasoning,
        )

    def stream(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        reasoning_effort: str | None = None,
        timeout: float | None = None,
    ) -> Iterator[str]:
        self.calls += 1
        payload = self._payload(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
            json_schema=None,
            reasoning_effort=reasoning_effort,
        )
        self.last_stream_usage = None                      # DEF-CC-018b: never inherit an earlier stream's count
        for event in self.post_sse("/chat/completions", payload):
            if event.get("usage"):
                # The final event of a stream sent with stream_options.include_usage carries the call's counts.
                self.last_stream_usage = self._usage(event)
            for choice in event.get("choices") or []:
                delta = choice.get("delta") or {}
                # A reasoning model streams its thinking as `reasoning_content` before
                # any `content`. We surface only the answer — but we remember that
                # reasoning happened, so an empty stream can be explained rather than
                # reported as a broken endpoint.
                if delta.get("reasoning_content"):
                    self.last_stream_had_reasoning = True
                if delta.get("content"):
                    yield delta["content"]

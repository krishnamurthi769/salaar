"""Anthropic Messages API provider."""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from apps.llm.providers.http import HTTPProvider
from apps.llm.types import ChatMessage, Completion, Usage

ANTHROPIC_VERSION = "2023-06-01"


class AnthropicProvider(HTTPProvider):
    name = "anthropic"

    def headers(self) -> dict[str, str]:
        return {
            "x-api-key": self.api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "Content-Type": "application/json",
        }

    @staticmethod
    def _split(messages: list[ChatMessage]) -> tuple[str, list[dict[str, Any]]]:
        """Anthropic takes the system prompt as a top-level field."""
        system_parts = [m.content for m in messages if m.role == "system"]
        turns = [
            {"role": m.role, "content": m.content}
            for m in messages
            if m.role in ("user", "assistant")
        ]
        return "\n\n".join(system_parts), turns

    def _payload(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        temperature: float,
        max_tokens: int,
        stream: bool,
    ) -> dict[str, Any]:
        system, turns = self._split(messages)
        payload: dict[str, Any] = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": turns,
            "stream": stream,
        }
        if system:
            payload["system"] = system
        return payload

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
        raw = self.post_json(
            "/v1/messages",
            self._payload(
                messages, model=model, temperature=temperature, max_tokens=max_tokens, stream=False
            ),
        )
        blocks = raw.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        usage = raw.get("usage") or {}
        return Completion(
            text=text,
            provider=self.name,
            model=raw.get("model", model),
            usage=Usage(
                input_tokens=int(usage.get("input_tokens", 0)),
                output_tokens=int(usage.get("output_tokens", 0)),
            ),
            finish_reason=raw.get("stop_reason", "stop"),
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
            messages, model=model, temperature=temperature, max_tokens=max_tokens, stream=True
        )
        for event in self.post_sse("/v1/messages", payload):
            if event.get("type") == "content_block_delta":
                delta = event.get("delta") or {}
                if delta.get("text"):
                    yield delta["text"]

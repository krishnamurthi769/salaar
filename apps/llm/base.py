"""The provider interface every model backend implements.

Two rules hold for every provider:
  * `calls` counts every outbound model call, so tests can assert that an
    out-of-scope request made *zero* downstream calls.
  * errors are raised as typed LLMError subclasses, never as raw HTTP errors.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import Any

from apps.llm.structured import validate_text
from apps.llm.types import ChatMessage, Completion


class LLMProvider(ABC):
    name: str = "base"

    def __init__(self) -> None:
        self.calls = 0

    # -- interface ---------------------------------------------------------
    @abstractmethod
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
        """Return a single completion."""

    @abstractmethod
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
        """Yield text chunks as they arrive."""

    # -- convenience -------------------------------------------------------
    def complete_json(
        self,
        messages: list[ChatMessage],
        *,
        model: str,
        schema: dict[str, Any],
        temperature: float = 0.0,
        max_tokens: int = 1024,
        reasoning_effort: str | None = None,
        timeout: float | None = None,
    ) -> Any:
        """Complete, then validate the response against `schema`."""
        completion = self.complete(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            json_schema=schema,
            timeout=timeout,
        )
        return validate_text(completion.text, schema)

    def reset_counter(self) -> None:
        self.calls = 0

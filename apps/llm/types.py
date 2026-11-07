"""Value types shared across the LLM layer. Deliberately provider-neutral."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["system", "user", "assistant", "tool"]


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: str | list[dict[str, Any]]
    name: str | None = None

    @property
    def text_content(self) -> str:
        if isinstance(self.content, str):
            return self.content
        if isinstance(self.content, list):
            parts = []
            for item in self.content:
                if isinstance(item, dict) and item.get("type") == "text":
                    parts.append(str(item.get("text", "")))
            return " ".join(parts)
        return str(self.content)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"role": self.role, "content": self.content}
        if self.name:
            payload["name"] = self.name
        return payload


@dataclass
class Usage:
    """Token accounting. Providers report these; the ledger consumes them in Phase 5."""

    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class Completion:
    text: str
    provider: str
    model: str
    usage: Usage = field(default_factory=Usage)
    finish_reason: str = "stop"
    #: A hybrid-reasoning model may return its thinking separately from its answer, and
    #: with a tight token budget it can spend the whole budget thinking. Keeping the two
    #: apart is what lets a caller tell "the model said nothing" from "the model was cut
    #: off mid-thought" — they need different fixes.
    reasoning: str = ""


@dataclass(frozen=True)
class ModelChoice:
    """A resolved (provider, model) pair for a given capability tier."""

    provider: str
    model: str
    tier: str

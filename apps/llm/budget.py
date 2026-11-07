"""Per-request token budget. The full metering ledger arrives in Phase 5; this is the
in-request guard that stops a runaway completion before it bills the user."""
from __future__ import annotations

from dataclasses import dataclass

from apps.llm.errors import BudgetExceeded
from apps.llm.types import Usage


@dataclass
class Budget:
    max_tokens: int
    used_tokens: int = 0

    @property
    def remaining(self) -> int:
        return max(0, self.max_tokens - self.used_tokens)

    def would_exceed(self, usage: Usage) -> bool:
        return self.used_tokens + usage.total > self.max_tokens

    def charge(self, usage: Usage) -> None:
        if self.would_exceed(usage):
            raise BudgetExceeded(
                f"Token budget of {self.max_tokens} would be exceeded "
                f"({self.used_tokens + usage.total} requested)."
            )
        self.used_tokens += usage.total

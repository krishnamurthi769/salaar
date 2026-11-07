"""A minimal circuit breaker, one per provider.

After `threshold` consecutive failures a provider is rested for `reset_after`
seconds. The clock is injectable so the behaviour is testable without waiting.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class _State:
    failures: int = 0
    opened_at: float | None = None


@dataclass
class CircuitBreaker:
    threshold: int = 5
    reset_after: float = 30.0
    clock: object = time.monotonic
    _states: dict[str, _State] = field(default_factory=dict)

    def _state(self, key: str) -> _State:
        return self._states.setdefault(key, _State())

    def state(self, key: str) -> str:
        st = self._state(key)
        if st.opened_at is None:
            return "closed"
        if self.clock() - st.opened_at >= self.reset_after:  # type: ignore[operator]
            return "half_open"
        return "open"

    def allow(self, key: str) -> bool:
        return self.state(key) != "open"

    def record_success(self, key: str) -> None:
        self._states[key] = _State()

    def record_failure(self, key: str) -> None:
        st = self._state(key)
        st.failures += 1
        if st.failures >= self.threshold:
            st.opened_at = self.clock()  # type: ignore[operator]

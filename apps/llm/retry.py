"""Retry with exponential backoff. The sleep function is injectable so tests are instant."""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import TypeVar

from apps.llm.errors import LLMError

logger = logging.getLogger("salaar.llm")

T = TypeVar("T")


def call_with_retries(
    fn: Callable[[], T],
    *,
    attempts: int = 3,
    base_delay: float = 0.25,
    max_delay: float = 4.0,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Call `fn`, retrying only errors that are marked retryable."""
    last: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except LLMError as exc:
            last = exc
            if not exc.retryable or attempt == attempts:
                raise
            delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
            logger.warning(
                "retrying provider call",
                extra={"event": "llm_retry", "attempt": attempt, "delay_s": delay},
            )
            sleep(delay)
    assert last is not None  # pragma: no cover - loop always raises or returns
    raise last

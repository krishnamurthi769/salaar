"""What served each model call, and what it cost in tokens (DEF-CC-018 v0.3, SIGN-15).

Billing needs two facts the router alone knows: which provider actually served a call (not the one the request was
routed to), and how many tokens it used. A real provider usually reports its tokens; when it does not (some streams,
or a non-streaming call collected from a stream) the count is estimated from the text, script by script, and marked
as estimated. Only real providers are billable: the fake model and the simulated vision provider never are.
"""
from __future__ import annotations

import math
import threading
import unicodedata
from dataclasses import dataclass, field

from django.conf import settings

#: Providers whose calls cost real money and may be charged to a founder. Anything else (the fake model, the
#: simulated vision provider, an unknown name) is never charged: the safe direction for the founder.
BILLABLE_PROVIDERS = frozenset({"sarvam", "openai", "anthropic"})

#: Unicode blocks of the Indic scripts with their own ratio (amendment 1). Ranges are inclusive.
_SCRIPT_BLOCKS = (
    (0x0900, 0x097F, "devanagari"),
    (0x0980, 0x09FF, "bengali"),
    (0x0A00, 0x0A7F, "gurmukhi"),
    (0x0A80, 0x0AFF, "gujarati"),
    (0x0B00, 0x0B7F, "odia"),
    (0x0B80, 0x0BFF, "tamil"),
    (0x0C00, 0x0C7F, "telugu"),
    (0x0C80, 0x0CFF, "kannada"),
    (0x0D00, 0x0D7F, "malayalam"),
)

#: Used if settings lack a ratio. The settings values are the ones that count (see USAGE_ESTIMATE_CHARS_PER_TOKEN).
_FALLBACK_RATIOS = {"latin": 4.0, "other": 2.0}

MEASURED, ESTIMATED, MIXED = "measured", "estimated", "mixed"


def is_billable(provider_name: str) -> bool:
    return provider_name in BILLABLE_PROVIDERS


def _script(ch: str) -> str | None:
    """The script of one character, or None for a "common" character (space, digit, punctuation, symbol, control)
    that takes the script of the text around it."""
    category = unicodedata.category(ch)
    if category[0] in "ZPSNC":
        return None
    code = ord(ch)
    if code <= 0x024F:
        return "latin"
    for low, high, name in _SCRIPT_BLOCKS:
        if low <= code <= high:
            return name
    return "other"


def script_counts(text: str) -> dict[str, int]:
    """Characters per script. A common character joins the script before it, or the one after it at the start of
    the text; text with no script at all (only digits and punctuation) counts as Latin."""
    scripts = [_script(ch) for ch in text]
    counts: dict[str, int] = {}
    current: str | None = None
    for index, script in enumerate(scripts):
        if script is not None:
            current = script
        elif current is None:                               # leading commons take the first script that follows
            current = next((s for s in scripts[index:] if s is not None), "latin")
        counts[current] = counts.get(current, 0) + 1
    return counts


def _ratios() -> dict[str, float]:
    configured = getattr(settings, "USAGE_ESTIMATE_CHARS_PER_TOKEN", None) or {}
    return {**_FALLBACK_RATIOS, **configured}


def estimate_tokens(text: str) -> int:
    """The script-aware estimate: the sum over scripts of characters / that script's characters-per-token ratio."""
    if not text:
        return 0
    ratios = _ratios()
    total = 0.0
    for script, count in script_counts(text).items():
        ratio = ratios.get(script) or ratios.get("other") or 2.0
        total += count / ratio
    return math.ceil(total)


@dataclass(frozen=True)
class CallUsage:
    provider: str            # the provider that SERVED the call (its own name), not the routed one
    model: str
    input_tokens: int
    output_tokens: int
    basis: str               # "measured" or "estimated"
    kind: str                # "complete" or "stream"

    @property
    def billable(self) -> bool:
        return is_billable(self.provider)

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class UsageRecord:
    """The calls one request made. Thread-safe: agent workers may share the router."""

    calls: list[CallUsage] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def add(self, call: CallUsage) -> None:
        with self._lock:
            self.calls.append(call)

    def _billable(self) -> list[CallUsage]:
        return [c for c in self.calls if c.billable]

    @property
    def total_tokens(self) -> int:
        return sum(c.total for c in self.calls)

    @property
    def billable_tokens(self) -> int:
        return sum(c.total for c in self._billable())

    @property
    def basis(self) -> str | None:
        """measured / estimated / mixed over the BILLABLE calls; None when nothing billable ran."""
        kinds = {c.basis for c in self._billable()}
        if not kinds:
            return None
        return kinds.pop() if len(kinds) == 1 else MIXED

    @property
    def estimated(self) -> bool:
        return any(c.basis == ESTIMATED for c in self._billable())

    @property
    def served_providers(self) -> list[str]:
        return sorted({c.provider for c in self.calls})

    @property
    def billable_cost_inr(self) -> float:
        """Priced per call from the served model. Non-billable calls cost ₹0."""
        from apps.llm.task_router import calculate_cost_inr
        return round(sum(calculate_cost_inr(c.provider, c.model, c.input_tokens, c.output_tokens)
                         for c in self._billable()), 6)


def measured_or_estimated(*, reported_in: int, reported_out: int, prompt: str, output: str) -> tuple[int, int, str]:
    """Use what the provider reported; estimate any part it did not. An empty output needs no report."""
    in_ok = reported_in > 0
    out_ok = reported_out > 0 or not output
    tokens_in = reported_in if in_ok else estimate_tokens(prompt)
    tokens_out = reported_out if reported_out > 0 else estimate_tokens(output)
    return tokens_in, tokens_out, (MEASURED if in_ok and out_ok else ESTIMATED)

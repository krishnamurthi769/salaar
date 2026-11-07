"""The event contract, checked on both sides at once.

An event is a promise between two files that never import each other. When the server adds
one and the browser has no branch for it, nothing fails — the event is silently dropped and
a feature quietly does not work. That is how `warning` was lost for several turns, and how
`verification` was being thrown away until this harness caught it.

These tests read both files and compare them, so the promise cannot drift in silence.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from apps.pipeline.streaming import EVENTS

CHAT_JS = Path("frontend/assets/chat.js")


def frontend_cases() -> set[str]:
    """Every `case "x":` in the browser's event switch."""
    return set(re.findall(r'case\s+"([a-z_]+)"\s*:', CHAT_JS.read_text()))


def pipeline_yields() -> set[str]:
    """Every event name the pipeline itself puts on the wire."""
    source = Path("apps/pipeline/pipeline.py").read_text()
    return set(re.findall(r'yield\s+\(\s*"([a-z_]+)"', source))


def test_every_event_on_the_wire_has_a_browser_branch():
    """The server must not emit anything the client cannot render."""
    unhandled = sorted(set(EVENTS) - frontend_cases())
    assert not unhandled, (
        f"the server can emit {unhandled} but chat.js has no case for them — "
        f"they would be dropped silently. Either handle them or remove them from EVENTS."
    )


def test_the_pipeline_only_emits_declared_events():
    """The pipeline must not invent an event outside the allow-list — `sse()` would raise."""
    undeclared = sorted(pipeline_yields() - set(EVENTS))
    assert not undeclared, (
        f"pipeline.py yields {undeclared}, which are not in streaming.EVENTS — "
        f"the response would fail at runtime with 'Unknown SSE event'."
    )


def test_no_dead_branches_in_the_browser():
    """A case for an event nobody sends is dead code; it hides the real contract."""
    emitted = pipeline_yields() | set(EVENTS)
    dead = sorted(frontend_cases() - emitted - {"greet"})
    assert not dead, (
        f"chat.js handles {dead}, which the server never emits. Remove them, or the switch "
        f"reads as more capable than it is. (`greet` is excluded: the greeting arrives as "
        f"a clarify whose payload carries type='greet'.)"
    )


@pytest.mark.parametrize("name", sorted(EVENTS))
def test_each_event_carries_an_object(name):
    """A malformed payload is worse than a missing event: the client crashes mid-render."""
    from apps.pipeline.streaming import sse

    frame = sse(name, {"ok": True})
    assert frame.startswith(f"event: {name}\n")
    assert '"ok": true' in frame
    assert frame.endswith("\n\n"), "an SSE frame must end with a blank line"


def test_an_unknown_event_is_refused_loudly():
    """Better a 500 in development than a silently dropped frame in production."""
    from apps.pipeline.streaming import sse

    with pytest.raises(ValueError, match="Unknown SSE event"):
        sse("not_a_real_event", {})

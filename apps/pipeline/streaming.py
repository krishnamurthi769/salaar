"""Server-sent-events helpers.

The wire contract is fixed: one `event:` line, one `data:` line, a blank line, and
the event names are the same ones the Phase 0 document specified.
"""
from __future__ import annotations

import json
from typing import Any

EVENTS = (
    "conversation", "question", "engine", "plan", "clarify", "refusal", "run", "step", "token",
    "visual", "citation", "verification", "usage", "limit", "done", "error",
    # A step that degraded but did not fail the request. Distinct from "error" so the
    # interface can say "your documents could not be searched" without implying the
    # answer is broken.
    "warning",
    # Emitted when a tool invocation halts and requires human approval before resuming.
    "approval_required",
    # Emitted for standardized transparent lifecycle stages
    "lifecycle",
    # Emitted for multimodal & creative deliverables (presentations, generated images)
    "deliverable",
)


def sse(event: str, data: dict[str, Any]) -> str:
    if event not in EVENTS:
        raise ValueError(f"Unknown SSE event '{event}'.")
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"

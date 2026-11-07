"""Typed contracts between agents.

Agents return structured results, never free-form conversation. The schema below
is what every worker must satisfy; the critic relies on it, so an agent that
returns prose instead of a result is a failure, not a partial success.
"""
from __future__ import annotations

from typing import Any

# Every worker result must satisfy this. `status` is what the completion contract
# keys off: a worker that cannot finish must say "failed" rather than return
# something quietly thinner.
WORKER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["agent", "status", "summary", "findings", "evidence", "risks"],
    "properties": {
        "agent": {"type": "string"},
        "status": {"type": "string", "enum": ["completed", "failed"]},
        "summary": {"type": "string"},
        "findings": {"type": "array", "items": {"type": "string"}},
        "evidence": {"type": "array", "items": {"type": "string"}},
        "risks": {"type": "array", "items": {"type": "string"}},
        "requires_review": {"type": "boolean"},
    },
}

CRITIC_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["passed", "reasons", "rework"],
    "properties": {
        "passed": {"type": "boolean"},
        "reasons": {"type": "array", "items": {"type": "string"}},
        "rework": {"type": "array", "items": {"type": "string"}},
        "unsupported_claims": {"type": "array", "items": {"type": "string"}},
    },
}

# The statuses a step may end in. Anything else is an unfinished step.
TERMINAL_STATUSES = ("done", "failed", "retry")

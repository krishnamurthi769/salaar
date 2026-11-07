"""Assemble the final response payloads. One shape for every outcome."""
from __future__ import annotations

from typing import Any

from apps.guardrails.service import GuardResult
from apps.pipeline.intent import Intent


def refusal(guard: GuardResult) -> dict[str, Any]:
    """Safe user-facing refusal. Never leak internal guardrail patterns or security logs."""
    return {
        "type": "refusal",
        "message": guard.refusal_message or (
            "I cannot act on instructions that attempt to override security controls or access protected system configurations. "
            "I am ready to help with your legitimate startup operations and business questions."
        ),
        "category": guard.scope.category,
        "in_scope_topics": [
            "validate an idea", "read a market", "cost a plan", "find the right people",
        ],
    }


def greet(intent: Intent, *, name: str = "") -> dict[str, Any]:
    """An opener, answered as a person would: warmly, briefly, and with somewhere to go.

    Deliberately not a model call. It costs nothing, answers instantly, and cannot
    hallucinate — which matters because this is the first thing a new user ever sees.
    """
    first = (name or "").strip().split(" ")[0]
    hello = f"Hello{', ' + first if first else ''}." if first else "Hello."
    return {
        "type": "greet",
        "message": (
            f"{hello} I'm Salaar — I help you think through a business decision and "
            f"hand back something you can act on.\n\n"
            f"Tell me what you are working on, in your own words and in any language you "
            f"are comfortable in. I will work out what you actually need, and if one detail "
            f"would change my answer I will ask for exactly that — not a form."
        ),
        # No example prompts. Answering "hi" with five buttons is a menu, not a
        # conversation — and the composer already offers starters underneath. A person
        # says hello and asks what you are working on.
        "suggestions": [],
        "questions": [],
    }


#: Why each question is asked. A menu with no reason reads as a form; a reason reads as
#: someone thinking about your problem.
_WHY = {
    "location": "Where you are changes what the market looks like — costs, competition and demand all differ by city.",
    "budget": "The budget decides what is actually possible, so I do not hand you a plan you cannot fund.",
    "horizon": "The timeframe decides how much detail belongs in the plan.",
    "operating_model": "Your cuisine and operating model directly affect equipment CapEx, packaging costs, and FSSAI licensing.",
    "agency_niche": "Your core service niche determines your client acquisition channels, contractor cost structure, and pricing models.",
}


def clarify(intent: Intent) -> dict[str, Any]:
    """Ask only what the answer depends on, and say why each thing is being asked."""
    goal = (intent.goal or "").strip()
    short = goal if len(goal) <= 90 else goal[:87].rstrip() + "…"
    return {
        "type": "clarify",
        "message": (
            f"Before I answer \u201c{short}\u201d, one thing I cannot work out from what "
            f"you wrote." if len(intent.questions) == 1 else
            f"Before I answer \u201c{short}\u201d, two things I cannot work out from what "
            f"you wrote."
        ),
        "questions": [
            {
                "id": q.id,
                "question": q.text,        # the field the interface renders
                "text": q.text,            # kept for older clients
                "options": q.options,
                "default": q.default,
                "why": _WHY.get(q.id, ""),
            }
            for q in intent.questions
        ],
    }


def answer_meta(*, citations: list[dict] | None, as_of: str | None) -> dict[str, Any]:
    """The freshness label and sources attached to an answer."""
    return {"citations": citations or [], "as_of": as_of}

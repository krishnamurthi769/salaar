"""DEF-CC-053 (SIGN-40, CC_INSTRUCTION_ECHO_SPEC.md E1): an answer that repeats SALAAR's own instructions.

On 6 Nov the model twice answered a founder with its whole input - the system prompt, the company context, the
specialists' section and the directive - and then looped on the question. Today's checks held those two back only by
luck (the copied format list read as a broken table); a copy without it was released as verified.

An answer repeats the instructions when it carries one of the section headers SALAAR writes into the model's input,
or shares at least ECHO_MIN_RUNS distinct runs of ECHO_RUN_WORDS words with SALAAR's instruction text. Measured on the
owner's 303 saved answers: the two leaks share 442 runs and carry 5 headers; the highest real answer ("what do you
do?", a fair description of SALAAR's role) shares 24 and carries none.

Only SALAAR's own instructions are compared: never the company sources and never the founder's question, so quoting a
document or restating the question can never set this.
"""
from __future__ import annotations

import re
from functools import lru_cache
from types import SimpleNamespace

#: The section headers SALAAR writes into the model's input (apps/pipeline/context.py, apps/pipeline/pipeline.py).
INSTRUCTION_HEADERS = (
    "--- COMPANY CONTEXT ---",
    "--- SPECIALIST FINDINGS",
    "--- HOW TO ANSWER THIS ONE ---",
    "--- ATTACHED FILES THAT COULD NOT BE READ ---",
    "--- LANGUAGE ---",
    "[CRITICAL EVIDENCE GUIDANCE]",
    "[MANDATORY FINANCIAL CLOSURE",
    "[AUTHORITATIVE BUSINESS BLUEPRINT",
)
ECHO_RUN_WORDS = 8
#: 2.5x the highest real answer measured (24), below the shortest copy measured (113, the opening rules alone).
ECHO_MIN_RUNS = 60

_WORD = re.compile(r"[a-z0-9₹%]+")


def _runs(text: str, n: int = ECHO_RUN_WORDS) -> set[str]:
    words = _WORD.findall(str(text or "").lower())
    return {" ".join(words[i:i + n]) for i in range(len(words) - n + 1)}


@lru_cache(maxsize=1)
def instruction_text() -> str:
    """SALAAR's instructions as the composer builds them, from the live prompt constants, with no source text and no
    question in it: the system prompt, the grounding rules, the source preamble, the specialists' rule and the
    context notes."""
    from apps.pipeline import context

    placeholder = SimpleNamespace(title="", source="", source_date=None, stale=False, text="")
    system = context.build_messages(question="", evidence=[placeholder], agent_summary=" ")[0].content
    # DEF-CC-070: the rules used when there are no sources are instructions too.
    return "\n\n".join([system, context.NO_EVIDENCE_NOTE, context.UNREADABLE_CONTEXT_NOTE, context.NO_SOURCE_RULES])


@lru_cache(maxsize=1)
def _instruction_runs() -> frozenset[str]:
    return frozenset(_runs(instruction_text()))


def shared_runs(answer: str) -> int:
    """How many distinct runs of ECHO_RUN_WORDS words the answer shares with SALAAR's instruction text."""
    return len(_runs(answer) & _instruction_runs())


def instructions_echoed(answer: str) -> bool:
    """True when the answer repeats SALAAR's own instructions (a header, or ECHO_MIN_RUNS shared runs)."""
    text = str(answer or "")
    if not text:
        return False
    if any(header in text for header in INSTRUCTION_HEADERS):
        return True
    return shared_runs(text) >= ECHO_MIN_RUNS

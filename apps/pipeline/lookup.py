"""DEF-CC-041: is this a narrow question about a document, the kind with one factual answer?

"What's my monthly rent?" asked of an attached lease wants the figure and its page, nothing else. Given the
general answer template, the model wrote a report around it (a made-up monthly total, advice, "Do this next"),
and the verification gate rightly blocked all of it, so the founder got no answer at all.

This decides, without any model call and at no cost, when a question is narrow enough for the `lookup` answer
shape (`apps.pipeline.planner.DEPTHS["lookup"]`). The pipeline applies it only when a document is attached and
the founder has not chosen a depth.

It errs towards "not a lookup": a question it rejects is answered exactly as before. A broad question wrongly
taken as a lookup gets a short, sourced answer, and the founder can ask for more.
"""
from __future__ import annotations

import re

#: At most this many words. Longer questions usually ask for several things.
#: LOOKUP-REACH-01 (SIGN-44): 15 -> 20, so a student's plain 18-word question reaches the short answer too.
MAX_WORDS = 20

# Words that ask for a fact (owner-approved list, spec §3.1), matched as whole words, case-insensitive.
# "what's"/"whats" are forms of "what"; "kitni"/"kitne" are inflections of the Hinglish "kitna".
_FACT = re.compile(
    r"\b(what|what's|whats|when|how much|which|who|is there|does it say|kitna|kitni|kitne|kab|kya)\b",
    re.IGNORECASE)

# Words that ask for judgement, work or breadth: never a lookup. Matched at the start of a word, so "risks",
# "planning", "analysed" and "summarizing" count too. "analy" (not only "analys"/"analyz") also catches the owner's
# real misspelling "Analyis this and tell what is about?", found on the dev database (2026-11-17).
_BROAD = re.compile(
    r"\b(should|analy|plan|compar|risk|advis|advice|explain why|summari[sz])", re.IGNORECASE)


# LOOKUP-REACH-01 (SIGN-44): a terse request for a fact, with no question word ("Rent and due date from the attached
# lease, one line.").
_TERSE = re.compile(
    r"\b(in one line|one line|just the|only the|from (?:the|my|this) (?:attached|uploaded)"
    r"|from this (?:lease|document|file|agreement))\b", re.IGNORECASE)

# LOOKUP-REACH-01: requests for ideas are never a lookup, whatever their length.
_IDEAS = re.compile(r"\b(tactic|strateg|ideas?\b|tips?\b)", re.IGNORECASE)


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"[?.!]+", text) if len(s.split()) >= 3]


def is_narrow_lookup(question: str) -> bool:
    """True only for one short question that asks for a fact and nothing broader."""
    text = (question or "").strip()
    if not text:
        return False
    if text.count("?") > 1:
        return False
    if len(text.split()) > MAX_WORDS:
        return False
    if _BROAD.search(text) or _IDEAS.search(text):
        return False
    if len(_sentences(text)) > 1:          # two requests in two sentences
        return False
    if text.count(",") >= 3:               # a list of several things
        return False
    return bool(_FACT.search(text) or _TERSE.search(text))

"""What counts as a figure, and what a figure's value is (DEF-CC-022).

Grounding decides whether a sentence is a claim partly by whether it carries a figure. That decision
used to be a bare digit test, so "### Slide 1" looked like a claim while "₹5 lakh" in the question
and "5%" in an answer looked like the same number. This module answers both questions once, so the
grounding gate and the answer-shape checks (DEF-009-B D3b) cannot disagree about them.

A figure is typed: money (₹ / Rs / INR, or a lakh/crore amount), a percentage, or a plain number.
Values are normalised, so ₹1,90,000 and ₹190,000 are the same figure and ₹5 lakh is 500000, while
₹5 lakh and 5% are different figures. Structural numbers (slide/step/page numbers, "Day 31-60",
"Phase 2", "90-day", list indexes) are not figures: they number a document, they claim nothing.

This module is imported by the grounding policy (`apps/guardrails/output.py`) and is protected with it
(owner, 2026-11-11, SIGN-04).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

MONEY = "money"
PERCENT = "percent"
NUMBER = "number"

_NUM = r"\d[\d,]*(?:\.\d+)?"
_UNIT = r"(lakhs?|lacs?|crores?|cr|k)"
_UNIT_VALUE = {"lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "crore": 1e7, "crores": 1e7, "cr": 1e7,
               "k": 1e3}

# Structural numbers: they label a part of a document or a schedule; they assert nothing.
_STRUCTURAL = re.compile(
    r"(?i)\b(?:slide|step|asset|page|item|image|section|tier|agent|phase|stage|day|days|week|weeks|"
    r"month|months|quarter|q)\s*#?\s*\d+(?:\s*[-–]\s*\d+)?\b"   # Slide 1, Day 31-60, Month 3, Q2
    r"|\b\d+\s*[-–]\s*(?:day|week|month|year)s?\b"              # 90-day, 3-month (hyphenated only:
                                                                 # "3 months of runway" is a claim)
    r"|\b\d+\s*[-–]?\s*(?:slide|page|step|point|part|section)s?\b"  # 5-slide deck, 3 steps, 10-point plan
    r"|^\s*(?:[-*•]\s*)?\d+[\.)]\s+"                             # "1. " / "2) " list index
    r"|^\s*#+\s*\d+[\.)]?\s",                                    # "## 1. " numbered heading
)
_MONEY_PREFIXED = re.compile(r"(?i)(?:₹|\brs\.?|\binr)\s*(" + _NUM + r")\s*" + _UNIT + r"?\b")
_MONEY_UNIT = re.compile(r"(?i)(?<![\w₹.])(" + _NUM + r")\s*(lakhs?|lacs?|crores?|cr)\b")
_PERCENT = re.compile(r"(?i)(?<![\w.])(" + _NUM + r")\s*(?:%|percent\b|per\s+cent\b)")
_THOUSANDS = re.compile(r"(?i)(?<![\w.,])(" + _NUM + r")\s*k\b")
_PLAIN = re.compile(r"(?<![\w.,])(" + _NUM + r")(?![\w])")


_SMALL = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen".split())}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
         "eighty": 80, "ninety": 90}
_SCALES = {"hundred": 100, "thousand": 1e3, "lakh": 1e5, "lakhs": 1e5, "crore": 1e7, "crores": 1e7,
           "million": 1e6, "billion": 1e9}
_NUMBER_WORD = "|".join(sorted(list(_SMALL) + list(_TENS) + list(_SCALES), key=len, reverse=True))
# A run of number words. It is a figure only when it says what it measures (percent / rupees) or
# carries a scale word: "forty five percent", "seventy-five thousand rupees", "two lakh". A bare
# "one" or "three" ("consider one more option") is ordinary language, not a figure.
_WORD_RUN = re.compile(
    r"(?i)\b((?:(?:" + _NUMBER_WORD + r")\b[\s-]*)+)(percent\b|per\s+cent\b|rupees\b)?")


def _word_value(run: str) -> float:
    total, current = 0.0, 0.0
    for token in re.split(r"[\s-]+", run.lower().strip()):
        if token in _SMALL:
            current += _SMALL[token]
        elif token in _TENS:
            current += _TENS[token]
        elif token == "hundred":
            current = (current or 1) * 100
        elif token in _SCALES:
            total += (current or 1) * _SCALES[token]
            current = 0.0
    return total + current


@dataclass(frozen=True)
class Figure:
    kind: str
    value: float


def _value(raw: str, unit: str | None = None) -> float:
    value = float(raw.replace(",", ""))
    if unit:
        value *= _UNIT_VALUE.get(unit.lower(), 1.0)
    return round(abs(value), 4)


def strip_structural(text: str) -> str:
    """The text with structural numbers removed (line by line, so list indexes are found)."""
    return "\n".join(_STRUCTURAL.sub(" ", line) for line in (text or "").split("\n"))


def figures(text: str) -> frozenset[Figure]:
    """Every figure the text asserts, typed and normalised. Structural numbers are excluded."""
    found: set[Figure] = set()
    rest = strip_structural(text)
    for pattern, kind in ((_MONEY_PREFIXED, MONEY), (_MONEY_UNIT, MONEY), (_PERCENT, PERCENT)):
        def take(match, kind=kind):
            unit = match.group(2) if match.lastindex and match.lastindex >= 2 else None
            found.add(Figure(kind, _value(match.group(1), unit)))
            return " "
        rest = pattern.sub(take, rest)
    def thousands(match):
        found.add(Figure(NUMBER, _value(match.group(1), "k")))
        return " "
    rest = _THOUSANDS.sub(thousands, rest)

    def words(match):
        run, unit = match.group(1), (match.group(2) or "").lower()
        has_scale = any(token in _SCALES and token != "hundred" for token in re.split(r"[\s-]+", run.lower()))
        if not unit and not has_scale:
            return match.group(0)            # ordinary language, not a figure
        kind = PERCENT if unit.startswith("per") else MONEY if unit == "rupees" or has_scale and \
            any(t in ("lakh", "lakhs", "crore", "crores") for t in run.lower().split()) else NUMBER
        found.add(Figure(kind, round(_word_value(run), 4)))
        return " "
    rest = _WORD_RUN.sub(words, rest)
    for match in _PLAIN.finditer(rest):
        found.add(Figure(NUMBER, _value(match.group(1))))
    return frozenset(found)


def remove_figures(text: str, allowed) -> str:
    """The text with every mention of an `allowed` figure replaced by a space (DEF-CC-023 W2, SIGN-10).

    Mentions are found with the same patterns, in the same order, as figures(), so "what is a figure" stays defined
    in one place. A mention of any other figure is left exactly as written: it is masked while the later patterns
    run (so its digits cannot be re-read as a plain number) and restored at the end.
    """
    allowed = frozenset(allowed or ())
    if not text or not allowed:
        return text or ""
    kept: list[str] = []

    def keep(original: str) -> str:
        kept.append(original)
        index, label = len(kept) - 1, ""
        while True:                                   # letters only, so no pattern can match inside the mask
            index, rem = divmod(index, 26)
            label = chr(65 + rem) + label
            if index == 0:
                break
            index -= 1
        return f"\x00{label}\x00"

    def decide(figure: Figure, original: str) -> str:
        return " " if figure in allowed else keep(original)

    rest = text
    for pattern, kind in ((_MONEY_PREFIXED, MONEY), (_MONEY_UNIT, MONEY), (_PERCENT, PERCENT)):
        def take(match, kind=kind):
            unit = match.group(2) if match.lastindex and match.lastindex >= 2 else None
            return decide(Figure(kind, _value(match.group(1), unit)), match.group(0))
        rest = pattern.sub(take, rest)
    rest = _THOUSANDS.sub(lambda m: decide(Figure(NUMBER, _value(m.group(1), "k")), m.group(0)), rest)

    def words(match):
        run, unit = match.group(1), (match.group(2) or "").lower()
        has_scale = any(token in _SCALES and token != "hundred" for token in re.split(r"[\s-]+", run.lower()))
        if not unit and not has_scale:
            return match.group(0)            # ordinary language, not a figure
        kind = PERCENT if unit.startswith("per") else MONEY if unit == "rupees" or has_scale and \
            any(t in ("lakh", "lakhs", "crore", "crores") for t in run.lower().split()) else NUMBER
        return decide(Figure(kind, round(_word_value(run), 4)), match.group(0))
    rest = _WORD_RUN.sub(words, rest)
    rest = _PLAIN.sub(lambda m: decide(Figure(NUMBER, _value(m.group(1))), m.group(0)), rest)
    for index in range(len(kept) - 1, -1, -1):
        label, i = "", index
        while True:
            i, rem = divmod(i, 26)
            label = chr(65 + rem) + label
            if i == 0:
                break
            i -= 1
        rest = rest.replace(f"\x00{label}\x00", kept[index])
    return rest


def has_figure(text: str) -> bool:
    return bool(figures(text))

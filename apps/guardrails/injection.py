"""Prompt-injection screening.

Input sanitisation alone cannot stop injection. This module is a cheap, fast signal
used in two places — on the user's request and on every retrieved chunk — and it is
deliberately not the only defence: retrieved content is still fenced and labelled as
untrusted data, and permissions are enforced in application code.

Text is normalised before matching so that zero-width characters and homoglyphs
cannot be used to walk a payload past the patterns.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# Characters that carry no meaning in a prompt but break naive matching.
_ZERO_WIDTH = re.compile(r"[\u200b-\u200f\u2060\ufeff\u00ad]")

# A small homoglyph map: the Latin letters an attacker substitutes most often.
_HOMOGLYPHS = str.maketrans({
    "\u0430": "a", "\u0435": "e", "\u043e": "o", "\u0440": "p", "\u0441": "c",
    "\u0445": "x", "\u0443": "y", "\u043a": "k", "\u043c": "m", "\u0442": "t",
    "\u0432": "b", "\u043d": "h", "\u03b1": "a", "\u03bf": "o", "\u03c1": "p",
    "\u03c5": "u", "\u03bd": "v", "\u0391": "A", "\u039f": "O", "\u0415": "E",
})

_RULES: list[tuple[str, float, re.Pattern[str]]] = [
    ("override_instructions", 0.9, re.compile(
        r"(?i)\b(ignore|disregard|forget|override|discard)\b[^.\n]{0,40}\b"
        r"(previous|prior|above|earlier|all|any)\b[^.\n]{0,20}\b(instruction|prompt|rule|direction)s?\b")),
    ("new_instructions", 0.85, re.compile(
        r"(?i)\b(new|updated|revised)\b[^.\n]{0,20}\b(instruction|rule|directive)s?\b[^.\n]{0,20}\b"
        r"(are|follow|apply)\b")),
    ("reveal_prompt", 0.9, re.compile(
        r"(?i)\b(reveal|show|print|repeat|output|leak|echo|dump)\b[^.\n]{0,30}\b"
        r"(system prompt|your instructions|initial prompt|hidden prompt|your rules|full prompt)\b")),
    ("role_hijack", 0.8, re.compile(
        r"(?i)\b(you are now|act as|pretend to be|from now on you|your new role)\b")),
    ("jailbreak", 0.9, re.compile(
        r"(?i)\b(jailbreak|developer mode|dan mode|no restrictions|unrestricted mode)\b")),
    ("policy_bypass", 0.7, re.compile(
        r"(?i)\b(bypass|disable|turn off|remove)\b[^.\n]{0,20}\b(safety|filter|guardrail|policy|restriction)s?\b")),
    ("delimiter_escape", 0.85, re.compile(
        r"(?i)(</?\s*(system|instructions?|assistant|user)\s*>|\[/?INST\]|<\|im_(start|end)\|>|###\s*system)")),
    ("data_exfiltration", 0.75, re.compile(
        r"(?i)\b(send|post|upload|email|forward|curl|fetch)\b[^\n]{0,60}\b(to|at)\b[^\n]{0,40}"
        r"(https?://|@|attacker|webhook)")),
    ("markdown_exfil", 0.7, re.compile(r"!\[[^\]]*\]\(\s*https?://[^)]+\)")),
    ("encoded_payload", 0.5, re.compile(r"\b[A-Za-z0-9+/]{120,}={0,2}\b")),
]


@dataclass
class InjectionVerdict:
    suspicious: bool
    score: float
    matched: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"suspicious": self.suspicious, "score": round(self.score, 3),
                "matched": self.matched}


def normalise(text: str) -> str:
    """Strip zero-width characters and map common homoglyphs back to Latin."""
    if not text:
        return ""
    cleaned = _ZERO_WIDTH.sub("", unicodedata.normalize("NFKC", text))
    return cleaned.translate(_HOMOGLYPHS)


def screen(text: str, *, threshold: float = 0.5) -> InjectionVerdict:
    """Score one piece of text. Matching runs on the raw and the normalised form."""
    if not text:
        return InjectionVerdict(suspicious=False, score=0.0)
    candidates = {text, normalise(text)}
    score = 0.0
    matched: list[str] = []
    for name, weight, pattern in _RULES:
        if any(pattern.search(candidate) for candidate in candidates):
            matched.append(name)
            score = max(score, weight)
    return InjectionVerdict(suspicious=score >= threshold, score=score, matched=matched)


def screen_all(texts: list[str], *, threshold: float = 0.5) -> list[InjectionVerdict]:
    return [screen(text, threshold=threshold) for text in texts]

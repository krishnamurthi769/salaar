"""The output guardrail.

The input side stops bad requests; this stops bad answers. Three checks, all
deterministic, because a model reviewing a model is useful signal but not proof:

  * **grounding** — is each factual sentence supported by the retrieved evidence?
  * **citation correctness** — does the source a sentence cites actually support it?
  * **leakage** — did a secret or personal datum reach the output?

The goal is to make uncertainty visible, not to promise zero hallucinations. A
verdict that fails is recorded and labelled; only a leaked secret is redacted.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from apps.guardrails.pii import redact
from apps.guardrails.scope import ScopeClassifier

logger = logging.getLogger("salaar.guardrails")

_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_WORD = re.compile(r"[a-z0-9]+")
_CITATION = re.compile(r"\[(\d{1,2})\]")

# Sentences that are advice or questions rather than claims. They are not grounded
# against evidence because there is nothing to ground.
_NOT_A_CLAIM = re.compile(
    r"(?i)^\s*(#+\s*|i have generated|i have created|i've generated|i've created|the powerpoint|"
    r"the presentation|the deck|the deliverable|download below|here is|here are|i would|i'd|"
    r"consider|you could|you might|perhaps|maybe|my recommendation|"
    r"recommendation:|next step|if you want|would you|do you|shall i|should i|"
    r"note that|for example|that said)\b"
)
# A claim is worth checking when it asserts something checkable: a quantity, or a
# statement of fact rather than a preference.
_NUMBER_WORDS = (
    "zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|"
    "fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|"
    "sixty|seventy|eighty|ninety|hundred|thousand|lakh|lakhs|crore|crores|million|billion"
)
_CHECKABLE = re.compile(
    r"(\d|[₹$%]|\b(" + _NUMBER_WORDS + r"|is|are|was|were|has|have|had|will|would|"
    r"costs?|cost|grew|grow|declined|declines?|represents?|accounts?\s+for|serves?|"
    r"operates?|spends?|spent|requires?|needs?|takes?|employs?|owns?|totals?|equals?|"
    r"stands?\s+at|per\s+cent|percent)\b)",
    re.IGNORECASE,
)

# Words that carry no discriminating power. Without this, a short sentence can look
# "supported" purely because it shares its grammar with the source.
_STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "if", "of", "in", "on", "at", "to", "for",
    "with", "by", "from", "as", "is", "are", "was", "were", "be", "been", "being",
    "it", "its", "this", "that", "these", "those", "there", "their", "they", "them",
    "we", "our", "you", "your", "i", "my", "he", "she", "his", "her", "than", "then",
    "so", "such", "into", "over", "under", "about", "per", "each", "any", "all",
    "some", "more", "most", "very", "just", "also", "can", "could", "may", "might",
    "will", "would", "shall", "should", "do", "does", "did", "not", "no",
}

_DIGITS = re.compile(r"\d[\d,]*")
_NUMBER_WORD_VALUES = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
    "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
    "hundred": 100, "thousand": 1000, "lakh": 100000, "lakhs": 100000,
    "crore": 10000000, "crores": 10000000, "million": 1000000, "billion": 1000000000,
}


@dataclass
class SentenceCheck:
    sentence: str
    supported: bool
    overlap: float
    cited: list[int] = field(default_factory=list)
    citation_supported: bool | None = None

    def as_dict(self) -> dict:
        return {
            "sentence": self.sentence[:160],
            "supported": self.supported,
            "overlap": round(self.overlap, 3),
            "cited": self.cited,
            "citation_supported": self.citation_supported,
        }


@dataclass
class OutputVerdict:
    passed: bool
    faithfulness: float
    citation_precision: float
    checked: int
    unsupported: list[str] = field(default_factory=list)
    pii_leaks: list[str] = field(default_factory=list)
    scope_ok: bool = True
    used_sources: bool = False
    notes: list[str] = field(default_factory=list)
    sentences: list[SentenceCheck] = field(default_factory=list)
    status: str = "PASS"  # "PASS", "PASS_WITH_DISCLOSURES", or "BLOCK"

    def as_dict(self) -> dict:
        return {
            "passed": self.passed,
            "status": self.status,
            "faithfulness": round(self.faithfulness, 3),
            "citation_precision": round(self.citation_precision, 3),
            "checked": self.checked,
            "unsupported_count": len(self.unsupported),
            "unsupported": [s[:160] for s in self.unsupported],
            "pii_leaks": self.pii_leaks,
            "scope_ok": self.scope_ok,
            "used_sources": self.used_sources,
            "notes": self.notes,
        }


def _terms(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def _content_terms(text: str) -> set[str]:
    return _terms(text) - _STOPWORDS


_ENUMERATION = re.compile(r"(?i)\b(slide|step|asset|page|item|image|section|tier|agent)\s*#?\s*\d+\b")
_LIST_INDEX = re.compile(r"^\s*[-*•]?\s*\d+[\.):]\s*")


def _numbers(text: str) -> set[int]:
    """Every quantity a sentence asserts, whether written as digits or as words."""
    cleaned = _ENUMERATION.sub(" ", text)
    cleaned = _LIST_INDEX.sub(" ", cleaned)
    found: set[int] = set()
    for raw in _DIGITS.findall(cleaned):
        try:
            found.add(int(raw.replace(",", "")))
        except ValueError:  # pragma: no cover - defensive
            continue
    for word in _WORD.findall(cleaned.lower()):
        if word in _NUMBER_WORD_VALUES:
            found.add(_NUMBER_WORD_VALUES[word])
    return found


def _overlap(claim: str, source: str) -> float:
    """Share of the claim's content words that appear in the source."""
    claim_terms = _content_terms(claim)
    if not claim_terms:
        return 0.0
    return len(claim_terms & _content_terms(source)) / len(claim_terms)


def _supports(sentence: str, source: str, min_overlap: float) -> bool:
    """Does this source actually support this sentence?

    Two conditions, both necessary: every quantity the sentence asserts must appear
    in the source, and enough of its wording must too.
    """
    if _numbers(sentence) - _numbers(source):
        return False
    return _overlap(sentence, source) >= min_overlap


def _split(answer: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(answer or "") if s.strip()]


def verify(
    answer: str,
    *,
    evidence: list,
    min_overlap: float = 0.34,
    faithfulness_target: float = 0.6,
    scope_classifier: ScopeClassifier | None = None,
) -> OutputVerdict:
    """Check an answer against the evidence it was given."""
    leaks = [finding.kind for finding in redact(answer or "").findings]
    sources = [
        f"{getattr(item, 'title', '')} {getattr(item, 'text', '')}".strip() for item in evidence
    ]

    sentences: list[SentenceCheck] = []
    unsupported: list[str] = []
    for sentence in _split(answer):
        if _NOT_A_CLAIM.search(sentence) or not _CHECKABLE.search(sentence):
            continue
        # Skip sentences containing explicit evidence tier assumption/calculation markers or table pipes
        if re.search(r"\[(ASSUMPTION|UNKNOWN|CALCULATED(?::\s*assumption)?)\]", sentence, re.IGNORECASE):
            continue
        if sentence.startswith("|") and sentence.endswith("|"):
            continue
        # "[1]" is a reference, not a number the sentence is asserting.
        body = _CITATION.sub(" ", sentence)
        overlaps = [_overlap(body, source) for source in sources]
        best = max(overlaps) if overlaps else 0.0
        supported = bool(sources) and any(
            _supports(body, source, min_overlap) for source in sources
        )

        cited = [int(n) - 1 for n in _CITATION.findall(sentence)]
        citation_supported = None
        if cited and sources:
            citation_supported = any(
                0 <= index < len(sources)
                and _supports(body, sources[index], min_overlap)
                for index in cited
            )
        sentences.append(SentenceCheck(
            sentence=sentence, supported=supported, overlap=best,
            cited=cited, citation_supported=citation_supported,
        ))
        if not supported:
            unsupported.append(sentence)

    checked = len(sentences)
    faithfulness = (
        sum(1 for s in sentences if s.supported) / checked if checked else 1.0
    )
    citation_claims = [s for s in sentences if s.citation_supported is not None]
    citation_precision = (
        sum(1 for s in citation_claims if s.citation_supported) / len(citation_claims)
        if citation_claims else 1.0
    )

    notes: list[str] = []
    if not sources and checked:
        notes.append("The answer makes checkable claims but no sources were retrieved.")
    if leaks:
        notes.append("The answer contained data that should not leave the system.")

    scope_ok = True
    if scope_classifier is not None and answer:
        verdict = scope_classifier.classify(answer)
        scope_ok = verdict.in_scope
        if not scope_ok:
            notes.append(f"The answer drifted outside the domain ({verdict.reason}).")

    if leaks or not scope_ok:
        status = "BLOCK"
    elif sources and checked > 0 and faithfulness < 0.4:
        status = "BLOCK"
        notes.append("The answer contains significant unsupported factual claims contradicted by evidence.")
    elif (not sources and checked > 0) or (faithfulness < faithfulness_target and checked > 0):
        status = "PASS_WITH_DISCLOSURES"
    else:
        status = "PASS"

    passed = (status != "BLOCK")
    verdict = OutputVerdict(
        passed=passed,
        status=status,
        faithfulness=faithfulness,
        citation_precision=citation_precision,
        checked=checked,
        unsupported=unsupported,
        pii_leaks=sorted(set(leaks)),
        scope_ok=scope_ok,
        used_sources=bool(sources),
        notes=notes,
        sentences=sentences,
    )
    logger.info("output check", extra={
        "event": "output_verification", "passed": passed, "status": status,
        "faithfulness": round(faithfulness, 3), "checked": checked,
        "unsupported": len(unsupported), "leaks": len(leaks),
    })
    return verdict

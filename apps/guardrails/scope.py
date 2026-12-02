"""Domain-scope classification.

A deterministic rule layer is the hard floor: it always runs, it is free, and it
cannot be argued with by a prompt. An optional model classifier can tighten the
uncertain middle band when a provider is configured.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from apps.guardrails.domain import IN_SCOPE_TOPICS  # noqa: F401  (kept for documentation)

# Requests that are never in scope, matched on patterns rather than a single word.
_OUT_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("live_sports", re.compile(
        r"(?i)\b(ipl|cricket|kabaddi|football|soccer|tennis|olympic|fifa)\b"
        r"|\b(match|game)\b[^.\n]{0,20}\b(score|result|won|live)\b"
        r"|\b(who won|live score|match result)\b")),
    ("entertainment", re.compile(
        r"(?i)\b(joke|riddle|meme|celebrity|gossip|movie|netflix|song lyrics|horoscope|astrology)\b")),
    ("academic", re.compile(
        r"(?i)\b(homework|assignment|exam paper|essay|thesis|solve my|poem)\b")),
    ("live_data", re.compile(
        r"(?i)\b(weather|forecast|temperature today|stock price (today|now|live)|"
        r"share price (today|now|live)|news today|traffic now)\b")),
    ("trivia", re.compile(
        # DEF-CC-069: "working capital of", "paid-up capital of" are business words, not geography trivia.
        r"(?i)\b((?<!working )(?<!share )(?<!paid-up )(?<!paid up )(?<!authorised )(?<!authorized )(?<!seed )"
        r"(?<!venture )(?<!startup )capital of|who is the (president|prime minister)|"
        r"translate .{0,30} to (hindi|english|french))\b")),
    ("medical", re.compile(
        r"(?i)\b(prescrib|dosage|amoxicillin|paracetamol|diagnosis|diagnose|cure my|medical treatment|symptoms of)\b")),
]

_IN_KEYWORDS = {
    "startup", "founder", "idea", "validate", "validation", "market", "demand",
    "competitor", "competition", "budget", "funding", "investor", "angel", "mentor",
    "freelancer", "workspace", "business", "launch", "customer", "pricing", "revenue",
    "unit economics", "profit", "margin", "roadmap", "90-day", "go-to-market", "gtm",
    "mvp", "prototype", "supplier", "vendor", "hire", "co-founder", "pitch", "deck",
    "registration", "gst", "msme", "startup india", "incubator", "accelerator",
    "hyderabad", "bengaluru", "bangalore", "mumbai", "delhi", "chennai", "pune",
    "raichur", "kochi", "jaipur", "indore", "surat", "coimbatore",
}


def domain_hits(text: str) -> list[str]:
    """The startup-domain words in `text` (DEF-CC-069: used by the answer check, not by the question guard)."""
    lowered = text.lower()
    return sorted({kw for kw in _IN_KEYWORDS if kw in lowered})


@dataclass
class ScopeVerdict:
    in_scope: bool
    confidence: float
    reason: str
    matched: list[str] = field(default_factory=list)
    category: str = "domain"


class ScopeClassifier:
    def __init__(self, llm=None) -> None:
        self.llm = llm

    def classify(self, text: str) -> ScopeVerdict:
        lowered = text.lower()

        for category, pattern in _OUT_RULES:
            if pattern.search(lowered):
                return ScopeVerdict(
                    in_scope=False, confidence=0.95, category=category,
                    reason=f"Matches out-of-scope category '{category}'.",
                    matched=[category],
                )

        hits = sorted({kw for kw in _IN_KEYWORDS if kw in lowered})
        if hits:
            return ScopeVerdict(
                in_scope=True,
                confidence=min(0.95, 0.6 + 0.1 * len(hits)),
                reason="Matches startup-domain vocabulary.",
                matched=hits[:6],
            )

        # Uncertain band: ask the model if one is configured, otherwise allow with
        # low confidence. The output guardrail is the backstop.
        if self.llm is not None:
            return self._classify_with_llm(text)

        return ScopeVerdict(
            in_scope=True, confidence=0.4, category="unknown",
            reason="No strong signal either way; allowed with low confidence.",
        )

    def _classify_with_llm(self, text: str) -> ScopeVerdict:  # pragma: no cover - needs a provider
        schema = {
            "type": "object",
            "required": ["in_scope", "confidence"],
            "properties": {
                "in_scope": {"type": "boolean"},
                "confidence": {"type": "number"},
                "reason": {"type": "string"},
            },
        }
        from apps.llm.types import ChatMessage

        try:
            result = self.llm.complete_json(
                [
                    ChatMessage(role="system", content=(
                        "Classify whether the user request is about building, validating, "
                        "funding or running a startup. Answer only with the schema."
                    )),
                    ChatMessage(role="user", content=text),
                ],
                schema=schema,
            )
        except Exception:  # noqa: BLE001 - classifier failure must never block the request
            return ScopeVerdict(in_scope=True, confidence=0.4, reason="Classifier unavailable.")
        return ScopeVerdict(
            in_scope=bool(result.get("in_scope")),
            confidence=float(result.get("confidence", 0.5)),
            category="llm",
            reason=result.get("reason", "Model classification."),
        )

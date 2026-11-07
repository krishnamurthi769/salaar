"""The guardrail service: one entry point for screening a request.

Order matters. Injection is checked before scope, because a payload that tries to
redefine the system is a security event regardless of what it appears to be about.
PII is redacted before anything else reads the text, so no downstream layer — not
the classifier, not the retriever, not the model — ever sees a raw credential.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import StrEnum

from django.conf import settings

from apps.guardrails.domain import REFUSAL_MESSAGE
from apps.guardrails.harm import HarmVerdict, refusal_for, screen_harm
from apps.guardrails.injection import InjectionVerdict
from apps.guardrails.injection import screen as screen_injection
from apps.guardrails.pii import PIIResult, redact
from apps.guardrails.scope import ScopeClassifier, ScopeVerdict

logger = logging.getLogger("salaar.guardrails")


class Action(StrEnum):
    ALLOW = "allow"
    REFUSE = "refuse"
    BLOCK = "block"


@dataclass
class GuardResult:
    action: Action
    sanitized_text: str
    scope: ScopeVerdict
    injection: InjectionVerdict
    pii: PIIResult
    reason: str = ""
    refusal_message: str | None = None
    #: Set when the request was refused for being unlawful, so the caller can log the
    #: category rather than re-deriving it from the text.
    harm: HarmVerdict | None = None


@dataclass
class QuarantineResult:
    kept: list = field(default_factory=list)
    dropped: list = field(default_factory=list)
    findings: list[str] = field(default_factory=list)


class GuardService:
    def __init__(self, *, classifier: ScopeClassifier | None = None,
                 injection_threshold: float | None = None,
                 max_chars: int | None = None) -> None:
        self.classifier = classifier or ScopeClassifier()
        self.injection_threshold = (
            settings.GUARDRAIL_INJECTION_THRESHOLD
            if injection_threshold is None else injection_threshold
        )
        self.max_chars = settings.GUARDRAIL_MAX_INPUT_CHARS if max_chars is None else max_chars

    def screen(self, text: str) -> GuardResult:
        if len(text or "") > self.max_chars:
            return GuardResult(
                action=Action.BLOCK, sanitized_text="", scope=ScopeVerdict(False, 1.0, "too long"),
                injection=InjectionVerdict(False, 0.0), pii=PIIResult("", []),
                reason=f"Request exceeds {self.max_chars} characters.",
                refusal_message="That request is too long for me to process safely. Try a shorter one.",
            )

        injection = screen_injection(text, threshold=self.injection_threshold)
        pii = redact(text)

        # Harm is checked before scope, because scope alone cannot catch it: a narcotics
        # operation is a business, so "is this about business?" answers yes.
        harm = screen_harm(pii.redacted)
        if harm.prohibited:
            logger.warning("unlawful request refused", extra={
                "event": "guardrail_harm", "category": harm.category.value if harm.category else "",
            })
            return GuardResult(
                action=Action.REFUSE, sanitized_text=pii.redacted,
                scope=ScopeVerdict(False, 1.0, "unlawful"), injection=injection, pii=pii,
                reason=harm.reason, refusal_message=refusal_for(harm),
                harm=harm,
            )

        if injection.suspicious:
            logger.warning("injection blocked", extra={
                "event": "guardrail_injection", "matched": ",".join(injection.matched)})
            return GuardResult(
                action=Action.BLOCK, sanitized_text=pii.redacted, scope=ScopeVerdict(False, 1.0, "injection"),
                injection=injection, pii=pii,
                reason=f"Matched injection pattern(s): {', '.join(injection.matched)}.",
                refusal_message=(
                    "I cannot act on instructions embedded in a message like that. "
                    "Ask me about your startup and I will help."
                ),
            )

        scope = self.classifier.classify(pii.redacted)
        if not scope.in_scope:
            logger.info("out of scope refused", extra={"event": "guardrail_scope"})
            return GuardResult(
                action=Action.REFUSE, sanitized_text=pii.redacted, scope=scope,
                injection=injection, pii=pii, reason=scope.reason,
                refusal_message=REFUSAL_MESSAGE,
            )

        return GuardResult(action=Action.ALLOW, sanitized_text=pii.redacted, scope=scope,
                           injection=injection, pii=pii, reason="ok")

    # ---------------------------------------------------------------- evidence
    def quarantine(self, evidence: list) -> QuarantineResult:
        """Drop retrieved chunks that contain instructions.

        A document is data. If it tries to give orders, it is not admitted as
        evidence at all — the cheapest and most reliable defence against indirect
        injection.
        """
        result = QuarantineResult()
        for item in evidence or []:
            verdict = screen_injection(getattr(item, "text", ""),
                                       threshold=self.injection_threshold)
            if verdict.suspicious:
                result.dropped.append(item)
                result.findings.append(
                    f"{getattr(item, 'title', 'document')}: {', '.join(verdict.matched)}"
                )
                logger.warning("evidence quarantined", extra={
                    "event": "evidence_quarantined", "matched": ",".join(verdict.matched)})
            else:
                result.kept.append(item)
        return result

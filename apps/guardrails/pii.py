"""PII and secret detection, and redaction.

The rule from the design: the model must never receive raw credentials or
unnecessary personal data. Redaction happens here, before anything leaves the
process, and the findings are recorded (not the values).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Order matters: secrets before generic patterns.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("api_key", re.compile(r"\b(?:sk|rk)-[A-Za-z0-9]{16,}\b")),
    ("aws_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{16,}")),
    ("secret_assignment", re.compile(
        r"(?i)\b(api[_\-]?key|secret|token|access[_\-]?key)\b\s*[:=]\s*\S{6,}")),
    ("password", re.compile(r"(?i)\bpassword\b\s*[:=]\s*\S+")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
    ("phone_in", re.compile(r"(?<![\d.])(?:\+91[\-\s]?)?[6-9]\d{9}(?![\d.])")),
    ("credit_card", re.compile(r"\b(?:\d[ -]?){13,19}\b")),
    ("aadhaar", re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b")),
    ("pan", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
]


@dataclass
class Finding:
    kind: str
    start: int
    end: int


@dataclass
class PIIResult:
    redacted: str
    findings: list[Finding] = field(default_factory=list)

    @property
    def kinds(self) -> list[str]:
        return sorted({f.kind for f in self.findings})

    @property
    def found(self) -> bool:
        return bool(self.findings)


def _luhn_ok(digits: str) -> bool:
    total, parity = 0, len(digits) % 2
    for i, ch in enumerate(digits):
        d = int(ch)
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def redact(text: str) -> PIIResult:
    """Return the text with secrets and personal data replaced by typed placeholders."""
    findings: list[Finding] = []
    redacted = text

    for kind, pattern in _PATTERNS:

        def _replace(match, k=kind):
            value = match.group(0)
            if k == "credit_card":
                digits = re.sub(r"\D", "", value)
                if not (13 <= len(digits) <= 19 and _luhn_ok(digits)):
                    return value  # a long number is not necessarily a card
            findings.append(Finding(kind=k, start=match.start(), end=match.end()))
            return f"[REDACTED:{k.upper()}]"

        redacted = pattern.sub(_replace, redacted)

    return PIIResult(redacted=redacted, findings=findings)

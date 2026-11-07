"""What a check-in should actually say.

The first version told you "a document was added" — which you already knew, because you
added it. A notification that reports your own action is noise with a timestamp.

This is the version with a reason to exist. It reads what is **in** the documents and tells
you about a date that is coming, before it costs you money:

    Your rent rises 8% on 1 April 2027 — about Rs 1,440 a month more.
    GSTR-3B is due in 4 days.
    Your FSSAI licence expires on 12 March.

Three sources, in order of how much they are worth to a founder:

1. **Dates inside their own documents** — a lease escalation, a licence expiry, a delivery
   deadline. These are specific to them and nobody else can tell them.
2. **Statutory dates** — GST, TDS and advance tax are the same for every business in India,
   and forgetting one is a penalty with interest.
3. **A gap** — a document that mentions a number and no GST line, or a cost with no date.

It stays quiet when there is nothing due. That is still the normal outcome.
"""
from __future__ import annotations

import datetime as dt
import logging
import re
from dataclasses import dataclass

logger = logging.getLogger("salaar.routines")

#: How far ahead to look. A month is long enough to act and short enough to stay quiet.
LOOKAHEAD_DAYS = 30

MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}

#: "1 April 2026", "1st April 2026", "April 1, 2026"
_DATE_WORDS = re.compile(
    r"\b(\d{1,2})(?:st|nd|rd|th)?\s+"
    r"(january|february|march|april|may|june|july|august|september|october|november|"
    r"december|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec)\.?\s+(\d{4})\b",
    re.IGNORECASE,
)
_DATE_NUMERIC = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b")
_MONTH_YEAR = re.compile(
    r"\b(january|february|march|april|may|june|july|august|september|october|november|"
    r"december)\s+(\d{4})\b",
    re.IGNORECASE,
)

#: What a date is about, so the card can say why it matters.
_CONTEXT = [
    (re.compile(r"(?i)\brent\b"), "rent"),
    (re.compile(r"(?i)\bescalat\w*|revis\w*|increase"), "escalation"),
    (re.compile(r"(?i)\blease\b"), "lease"),
    (re.compile(r"(?i)\blicen[cs]e|fssai|trade licence|shop.{0,5}establishment"), "licence"),
    (re.compile(r"(?i)\binsurance|policy\b"), "insurance"),
    (re.compile(r"(?i)\bexpir\w*|renew\w*|due\b"), "expiry"),
    (re.compile(r"(?i)\bdeposit\b"), "deposit"),
]


@dataclass
class Deadline:
    when: dt.date
    title: str
    body: str
    suggestion: str
    kind: str = "deadline"

    @property
    def days_away(self) -> int:
        return (self.when - dt.date.today()).days


def _parse_dates(text: str) -> list[tuple[dt.date, str]]:
    """Every date in the text, with the sentence it appeared in."""
    found: list[tuple[dt.date, str]] = []
    for match in _DATE_WORDS.finditer(text):
        day, month_name, year = match.groups()
        month = MONTHS.get(month_name.lower())
        if not month:
            continue
        try:
            when = dt.date(int(year), month, int(day))
        except ValueError:
            continue
        found.append((when, _sentence_around(text, match.start())))
    for match in _DATE_NUMERIC.finditer(text):
        day, month, year = match.groups()
        try:
            when = dt.date(int(year), int(month), int(day))
        except ValueError:
            continue
        found.append((when, _sentence_around(text, match.start())))
    return found


def _sentence_around(text: str, index: int) -> str:
    start = max(text.rfind(".", 0, index), text.rfind("\n", 0, index)) + 1
    end = text.find(".", index)
    end = len(text) if end == -1 else end + 1
    return " ".join(text[start:end].split())[:240]


def _what(text: str) -> str:
    for pattern, label in _CONTEXT:
        if pattern.search(text):
            return label
    return ""


def check_dates_in_documents(owner) -> list[Deadline]:
    """Dates inside the person's own documents that fall inside the window."""
    from apps.knowledge.models import Document

    today = dt.date.today()
    horizon = today + dt.timedelta(days=LOOKAHEAD_DAYS)
    found: list[Deadline] = []
    seen: set[tuple[dt.date, str]] = set()

    documents = Document.objects.filter(
        owner=owner, status=Document.Status.INDEXED).order_by("-created_at")[:20]

    for document in documents:
        text = document.pending_text or ""
        if not text:
            # The body is released once indexed; fall back to the chunks.
            text = " ".join(document.chunks.values_list("text", flat=True)[:40])
        if not text:
            continue

        for when, sentence in _parse_dates(text):
            if not (today <= when <= horizon):
                continue
            subject = _what(sentence) or "a date"
            key = (when, subject)
            if key in seen:
                continue
            seen.add(key)

            days = (when - today).days
            found.append(Deadline(
                when=when,
                title=f"{subject.title()} on {when:%d %B} — {days} day{'s' if days != 1 else ''} away",
                body=f"In “{document.title}”: {sentence}",
                suggestion=(
                    f"What does this mean for me: {sentence} "
                    f"({document.title})"
                ),
                kind="deadline",
            ))
    return found


def check_statutory(owner) -> list[Deadline]:
    """The dates every Indian business shares, and forgetting one costs money."""
    today = dt.date.today()
    horizon = today + dt.timedelta(days=LOOKAHEAD_DAYS)
    found: list[Deadline] = []

    def next_monthly(day: int) -> dt.date:
        """The next occurrence of a monthly deadline."""
        candidate = today.replace(day=day)
        if candidate < today:
            month = today.month % 12 + 1
            year = today.year + (1 if today.month == 12 else 0)
            candidate = dt.date(year, month, day)
        return candidate

    # GSTR-3B: the 20th of every month. The one a small business most often misses.
    gst = next_monthly(20)
    if today <= gst <= horizon:
        found.append(Deadline(
            when=gst, kind="statutory",
            title=f"GSTR-3B due {gst:%d %B} — {(gst - today).days} days away",
            body=("The monthly GST return. Late filing carries a fee per day plus 18% "
                  "interest on any tax unpaid."),
            suggestion="What do I need to file GSTR-3B this month, and what happens if I am late?",
        ))

    # TDS: the 7th of the following month.
    tds = next_monthly(7)
    if today <= tds <= horizon:
        found.append(Deadline(
            when=tds, kind="statutory",
            title=f"TDS deposit due {tds:%d %B} — {(tds - today).days} days away",
            body=("Tax deducted on salaries, rent or contractor payments must be deposited "
                  "by the 7th. Interest accrues at 1% a month after that."),
            suggestion="Which payments of mine need TDS deducted, and how do I deposit it?",
        ))

    # Advance tax: four instalments a year.
    for when in (dt.date(today.year, 6, 15), dt.date(today.year, 9, 15),
                 dt.date(today.year, 12, 15), dt.date(today.year + 1, 3, 15)):
        if today <= when <= horizon:
            found.append(Deadline(
                when=when, kind="statutory",
                title=f"Advance tax instalment due {when:%d %B}",
                body=("A quarter of the year's estimated tax is due. Missing an instalment "
                      "attracts interest under section 234C."),
                suggestion="How do I estimate and pay advance tax for my business?",
            ))
            break
    return found


#: A check-in that lists everything is a dump. Three is a decision.
MAX_CARDS = 3


def check_deadlines(routine) -> list:
    """Every deadline worth a card, soonest first."""
    deadlines = check_dates_in_documents(routine.owner) + check_statutory(routine.owner)
    deadlines.sort(key=lambda d: d.when)
    return deadlines[:MAX_CARDS]

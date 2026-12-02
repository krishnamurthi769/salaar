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
    unsourced_money: list[str] = field(default_factory=list)   # DEF-CC-032: sentences that block on money
    faithfulness_blocked: bool = False                         # the ratio rule blocked (not only money)
    instructions_echoed: bool = False                          # DEF-CC-053: the answer repeats SALAAR's instructions
    contradicted: list[str] = field(default_factory=list)      # DEF-CC-025: money the sources give for something else

    def as_dict(self) -> dict:
        payload = {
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
            "unsourced_money": [s[:160] for s in self.unsourced_money],
            "faithfulness_blocked": self.faithfulness_blocked,
        }
        if self.instructions_echoed:
            # DEF-CC-053: only when set, so every other answer's payload (and the stream) is byte-for-byte as before.
            payload["instructions_echoed"] = True
        if self.contradicted:
            # DEF-CC-025: a count only (never the sentences), and only when set, so every other payload is unchanged.
            payload["contradicted_count"] = len(self.contradicted)
        return payload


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


def _overlap_pre(claim_terms: set[str], source_terms: set[str]) -> float:
    """_overlap() on already-tokenised text (DEF-CC-024: each source is tokenised once per call)."""
    if not claim_terms:
        return 0.0
    return len(claim_terms & source_terms) / len(claim_terms)


def _supports_pre(claim_terms: set[str], claim_numbers: set[int], source_terms: set[str],
                  source_numbers: set[int], min_overlap: float) -> bool:
    """_supports() on already-tokenised text: the same two conditions, in the same order."""
    if claim_numbers - source_numbers:
        return False
    return _overlap_pre(claim_terms, source_terms) >= min_overlap


#: DEF-CC-032 (SIGN-13): money in no source blocks, when at least one source was retrieved (scope b). A module flag
#: so the direction test (governance rule 12) can compare the committed behaviour with the rule on.
MONEY_RULE_ENABLED = True
NO_SOURCE_FIGURES_NOTE = "Figures in this answer are not verified against any document."

#: DEF-CC-025 (SIGN-49, CC_OPEN_LIST_2026-12-01.md; rule 12 - tighten only): a money figure the sources give for
#: something else. "The monthly rent is Rs 96,000 [1]" was supported by a lease page holding the deposit's Rs 96,000
#: and, elsewhere, the words "monthly rent": every number and enough words appeared somewhere in the source. Now a
#: supported sentence is CONTRADICTED when, for one of its money figures, the source sentence around another amount
#: matches the words next to that figure in the claim better than any source sentence stating the figure itself.
#: Applied last in verify(): it only raises a status to BLOCK and adds a count; no other field moves. A module flag
#: so the direction test can compare with the rule off.
CONTRADICTION_RULE_ENABLED = True
#: DEF-CC-029 (SIGN-49; rule 12 - lifts only): match money and percent figures by normalised value, not raw digits. A
#: module flag so the direction test can compare with the rule off.
NORMALISED_FIGURE_MATCH = True
#: DEF-CC-025b (SIGN-49; rule 12 - tighten only): the contradiction check also reads amounts written another way (lakh,
#: crore), through DEF-CC-029's normalised comparison. A module flag so the direction test can compare with it off.
CONTRADICTION_READS_NORMALISED = True
#: DEF-CC-026 (SIGN-49; rule 12 - lifts only): a sentence that combines facts from two passages is supported when every
#: clause is (see verify). A module flag so the direction test can compare with the rule off.
CLAUSE_SUPPORT = True
#: DEF-CC-069 (SIGN-49; rule 12 - lifts only): an answer about building something is not held back as out of scope
#: for one everyday word (see verify). A module flag so the direction test can compare with the rule off.
ANSWER_SCOPE_DOMAIN_LIFT = True
_LIFTABLE_SCOPE_CATEGORIES = frozenset({"live_sports", "entertainment", "academic", "live_data", "trivia"})
CLAUSE_MIN_OVERLAP = 0.5
_CLAUSE_BREAK = re.compile(r"(,(?!\d)|;|\s(?:and|but|while|whereas)\s)", re.IGNORECASE)   # captured: split keeps them
_MAX_CLAUSES = 6
_SOURCE_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n\s*\n")
_AMOUNT_WORDS = frozenset({"rs", "inr", "rupee", "rupees", "lakh", "lakhs", "lac", "lacs", "crore", "crores", "cr"})
_NEAR_BEFORE, _NEAR_AFTER = 4, 2          # the claim's words that say what a figure is: 4 before it, 2 after
_HEADING_WORDS = 5                         # "Monthly rent." before "Rs 48,000 per month" is that amount's heading


def _topic_list(text: str) -> list[str]:
    """Content words in order, without digits or amount words ("Rs", "lakh")."""
    return [w for w in _WORD.findall(text.lower())
            if w not in _STOPWORDS and not w.isdigit() and w not in _AMOUNT_WORDS]


def _money_spans(text: str) -> list[tuple[int, int, float]]:
    """(start, end, value) of each money amount, read exactly as figures() reads it."""
    from apps.guardrails.figures import _MONEY_PREFIXED, _MONEY_UNIT, _value
    spans: list[tuple[int, int, float]] = []
    for pattern in (_MONEY_PREFIXED, _MONEY_UNIT):
        for match in pattern.finditer(text):
            if any(start <= match.start() < end for start, end, _ in spans):
                continue
            unit = match.group(2) if match.lastindex and match.lastindex >= 2 else None
            spans.append((match.start(), match.end(), _value(match.group(1), unit)))
    return spans


def _money_contexts(source: str) -> list[tuple[float, set[str]]]:
    """Each money amount in a source with the words of its sentence (plus a short heading sentence before it)."""
    parts = [p for p in _SOURCE_SENTENCE.split(source or "") if p.strip()]
    found: list[tuple[float, set[str]]] = []
    for index, part in enumerate(parts):
        spans = _money_spans(part)
        if not spans:
            continue
        words = set(_topic_list(part))
        previous = parts[index - 1] if index else ""
        if previous and not _DIGITS.search(previous) and len(previous.split()) <= _HEADING_WORDS:
            words |= set(_topic_list(previous))
        found.extend((value, words) for _start, _end, value in spans)
    return found


def _contradicted_figures(sentence: str, contexts: list[tuple[float, set[str]]], allowed,
                          ties: bool = False) -> list[float]:
    """The sentence's money figures that the sources state for something else (see CONTRADICTION_RULE_ENABLED).

    `ties=True` (DEF-CC-026's lift only) also returns a figure whose own context merely TIES with another amount's:
    a lift must not rest on an amount the sources could be giving for something else."""
    from apps.guardrails.figures import MONEY, Figure
    whole = set(_topic_list(sentence))
    spans = _money_spans(sentence)
    # Each content word of the claim describes the amount nearest to it (4 words before it, or 2 after), so in
    # "the rent of Rs 48,000 is half of the deposit of Rs 96,000", "deposit" belongs to Rs 96,000.
    near_words: dict[int, set[str]] = {i: set() for i in range(len(spans))}
    for match in _WORD.finditer(sentence.lower()):
        word = match.group(0)
        if word in _STOPWORDS or word.isdigit() or word in _AMOUNT_WORDS:
            continue
        if any(start <= match.start() < end for start, end, _ in spans):
            continue
        best = None
        for i, (start, end, _value) in enumerate(spans):
            if match.end() <= start:
                distance = len(_topic_list(sentence[match.start():start]))          # counting the word itself
                if distance > _NEAR_BEFORE:
                    continue
            elif match.start() >= end:
                distance = len(_topic_list(sentence[end:match.end()]))
                if distance > _NEAR_AFTER:
                    continue
            else:
                continue
            if best is None or distance < best[0]:
                best = (distance, i)
        if best is not None:
            near_words[best[1]].add(word)
    bad: list[float] = []
    for i, (start, end, value) in enumerate(spans):
        if Figure(MONEY, value) in allowed:
            continue                               # the founder's or the plan's own figure (Allowances A, C)
        terms = near_words[i] or whole
        own = [len(terms & words) for amount, words in contexts if amount == value]
        if not terms or not own:
            continue                               # not in any source: the number test already decides
        other = max((len(terms & words) for amount, words in contexts if amount != value), default=0)
        beaten = other >= max(own) if ties else other > max(own)
        if beaten and (other >= 2 or other == len(terms)):
            bad.append(value)
    return bad
_ARITHMETIC = re.compile(r"(?i)[+×*=]|\bx\b|\bplus\b|\bminus\b|\btimes\b|\bless\b|(?<=\s)[-−](?=\s)")


def _shown_derivation(text: str, figs, result, sourced) -> bool:
    """DEF-CC-032 §3: `result` is worked out in `text` from sourced figures: an operator is written, and two or more
    sourced money figures sum to it (or the larger minus the smaller does), or a sourced money figure times a plain
    number does. Within 0.5% (or ₹1) for rounding. One operation only; percentages are not covered."""
    from apps.guardrails.figures import MONEY, NUMBER
    if not _ARITHMETIC.search(text):
        return False
    tolerance = max(1.0, 0.005 * result.value)
    others = [f for f in figs if f != result]
    money = [f for f in others if f.kind == MONEY]
    if len(money) >= 2 and all(f in sourced for f in money):
        if abs(sum(f.value for f in money) - result.value) <= tolerance:
            return True
        smaller, larger = sorted(f.value for f in money)[-2:]
        if abs((larger - smaller) - result.value) <= tolerance:
            return True
    plain = [f for f in others if f.kind == NUMBER]
    return any(m in sourced and abs(m.value * n.value - result.value) <= tolerance for m in money for n in plain)


def _split(answer: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(answer or "") if s.strip()]


#: DEF-CC-022 Rule 2: a tagged claim loses its exemption when a retrieved source is on its topic.
#: Measured on the dev knowledge base (spec §7.2/§8.2): directional, not statistically established,
#: so verify() logs counters (D5) for the confirmed review rule. Topic overlap ignores numbers, because
#: a contradicted figure must not lower the score meant to show the source is about the same thing.
TOPIC_OVERLAP = 0.60
#: Below this many non-numeric content words a tagged claim is not topic-tested (recorded limit, §8.1).
TAG_TERM_FLOOR = 5
_TIER_TAG = re.compile(r"\[(ASSUMPTION|UNKNOWN|CALCULATED(?::\s*assumption)?)\]", re.IGNORECASE)


def _topic_terms(text: str) -> set[str]:
    return {term for term in _content_terms(text) if not term.isdigit()}


def _on_topic(sentence: str, sources: list[str], threshold: float) -> bool:
    terms = _topic_terms(sentence)
    if not terms:
        return False
    return any(len(terms & _topic_terms(source)) / len(terms) >= threshold for source in sources)


from apps.guardrails.pii import _PATTERNS as _PII_PATTERNS

_PII = dict(_PII_PATTERNS)


_SPACED_PHONE = re.compile(r"(?<![\d.])(?:\+?91[\s\-]?)?[6-9](?:[\s\-]?\d){9}(?![\d])")


def _phone_key(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())[-10:]


def _without_founder_contacts(answer: str, founder_inputs: str) -> str:
    """DEF-CC-058: the answer with the founder's own emails and phone numbers replaced by a neutral word, for the leak
    check only. Values are matched exactly (emails without regard to case; phones by their 10 digits), and only values
    that the same patterns find in the founder's own inputs count."""
    if not founder_inputs or not answer:
        return answer
    own_emails = {m.group(0).lower() for m in _PII["email"].finditer(founder_inputs)}
    # Phones as founders write them: "+91 98765 43210", "98765-43210" or "9876543210".
    own_phones = {_phone_key(m.group(0)) for m in _SPACED_PHONE.finditer(founder_inputs)}
    if not own_emails and not own_phones:
        return answer
    out = _PII["email"].sub(lambda m: "founder-contact" if m.group(0).lower() in own_emails else m.group(0), answer)
    return _PII["phone_in"].sub(lambda m: "founder-contact" if _phone_key(m.group(0)) in own_phones else m.group(0), out)


def verify(
    answer: str,
    *,
    evidence: list,
    min_overlap: float = 0.34,
    faithfulness_target: float = 0.6,
    scope_classifier: ScopeClassifier | None = None,
    given_figures: frozenset = frozenset(),
    plan_figures: frozenset = frozenset(),
    topic_overlap: float = TOPIC_OVERLAP,
    emit_counters: bool = True,
    support_evidence: list = (),
    support_limited: list = (),
    founder_inputs: str = "",
) -> OutputVerdict:
    """Check an answer against the evidence it was given.

    DEF-CC-022: four kinds of sentence used to skip checking entirely: an opening phrase from the
    advice list, a markdown heading, a tier tag, and a table row. Each still skips when it carries
    no figure. When it carries a figure, it is checked like any claim, except that:
      * a figure the founder gave (`given_figures`) or the authoritative plan holds (`plan_figures`)
        is a restated input, not a new claim (Allowances A and C);
      * structural numbers (Slide 1, Day 31-60, 90-day) are not figures (Allowance B);
      * a tagged claim keeps its exemption unless a retrieved source is on its topic (Rule 2).
    DEF-CC-023 (SIGN-10, SIGN-11; GATE_FIXES_SPEC.md Part 1) widens Allowances A and C to every sentence, as a
    rescue only: a sentence that would be unsupported is not counted if its figures are all founder or plan
    figures (W1), and is supported if a source supports it once those figures are taken out (W2). A supported
    sentence is never touched, so this lifts verdicts and never tightens one. Matching is by typed, normalised
    value (`figures.Figure`).

    DEF-CC-024: `support_evidence` is every segment of the attached documents whose retrieved segments
    the answer was composed from, each a separate source. It counts only for "is this sentence
    supported?" (and the best overlap reported). Citations, Rule 2's on-topic test and the no-sources
    rule still read `evidence`. `support_limited` holds one disclosure sentence per document too large
    to check in full: each is added to the notes and turns a clean PASS into PASS_WITH_DISCLOSURES.
    It never lifts a BLOCK.
    """
    from apps.guardrails.figures import MONEY, PERCENT, figures, remove_figures

    # DEF-CC-058 (SIGN-46, rule 12 - lifts only): an email or Indian phone number the founder gave in this request (in
    # the question or their own attached files) is theirs, not a leak. Only those exact values are set aside before
    # the leak check; every other finding - secrets, passwords, cards, Aadhaar, PAN, anyone else's contact - stands.
    leaks = [finding.kind for finding in redact(_without_founder_contacts(answer or "", founder_inputs)).findings]
    sources = [
        f"{getattr(item, 'title', '')} {getattr(item, 'text', '')}".strip() for item in evidence
    ]
    # DEF-CC-024: support-only sources (see the docstring), and the disclosures for documents not checked in full.
    support_sources = [
        f"{getattr(item, 'title', '')} {getattr(item, 'text', '')}".strip() for item in (support_evidence or ())
    ]
    limited = [str(note) for note in (support_limited or ()) if note]
    # Tokenise each source once per call, not once per sentence: a long source made verify() take seconds.
    # Local to this call, so no document text outlives the request. Same rule as _supports() and _overlap().
    tokenised = [(_content_terms(source), _numbers(source)) for source in sources]
    every_source = tokenised + [(_content_terms(source), _numbers(source)) for source in support_sources]
    given = frozenset(given_figures or ())
    allowed = given | frozenset(plan_figures or ())
    counters = {
        "tagged_seen": 0, "tag_exemption_removed": 0, "tag_exemption_removed_unsupported": 0,
        "tag_exemption_kept_offtopic": 0, "tag_exemption_kept_floor": 0,
        "table_rows_checked": 0, "table_rows_unsupported": 0,
        "allowance_given_hits": 0, "allowance_plan_hits": 0,
        "unrelated_sources_disclosed": 0, "unsourced_money_blocks": 0,
    }
    assumptions_kept = 0

    sentences: list[SentenceCheck] = []
    source_figure_sets = None        # DEF-CC-029: each source's money/percent figures, read once when first needed
    money_contexts = None            # DEF-CC-025: each source amount with its words, read once when first needed
    normalised_contradicted: list[str] = []   # DEF-CC-025b: sentences DEF-CC-029 refused to lift as contradicted
    sentence_terms: list[set] = []   # DEF-CC-028: each checked sentence's terms, for the relevance test
    money_candidates: list[str] = []  # DEF-CC-032: unsupported checked sentences, and [CALCULATED] lines kept exempt
    unsupported: list[str] = []
    for sentence in _split(answer):
        tagged = bool(_TIER_TAG.search(sentence))
        is_row = sentence.startswith("|") and sentence.endswith("|")
        phrase_exempt = bool(_NOT_A_CLAIM.search(sentence)) or not _CHECKABLE.search(sentence)
        path = None
        if tagged or is_row or phrase_exempt:
            if tagged:
                counters["tagged_seen"] += 1
            plain = _CITATION.sub(" ", _TIER_TAG.sub(" ", sentence))
            figs = figures(plain)
            if not figs:
                continue                      # no figure: the exemption stands, as before
            if figs <= allowed:               # restated founder or plan figures (Allowances A, C)
                counters["allowance_given_hits" if figs <= given else "allowance_plan_hits"] += 1
                continue
            if tagged:
                # DEF-CC-032: a [CALCULATED] money figure must show its working even when the tag keeps its
                # exemption; the tag is not reliable yet (DEF-CC-020). [ASSUMPTION]/[UNKNOWN] are a known hole.
                calculated = _TIER_TAG.search(sentence).group(1).upper().startswith("CALCULATED")
                if len(_topic_terms(plain)) < TAG_TERM_FLOOR:
                    counters["tag_exemption_kept_floor"] += 1
                    assumptions_kept += 1
                    if calculated:
                        money_candidates.append(plain)
                    continue
                if not _on_topic(plain, sources, topic_overlap):
                    counters["tag_exemption_kept_offtopic"] += 1
                    assumptions_kept += 1
                    if calculated:
                        money_candidates.append(plain)
                    continue
                counters["tag_exemption_removed"] += 1
                path = "tag"
            elif is_row:
                counters["table_rows_checked"] += 1
                path = "row"
            # otherwise Rule 1: an advice opening or heading carrying a figure is a claim.
        # "[1]" is a reference, not a number the sentence is asserting.
        body = _CITATION.sub(" ", sentence)
        body_terms, body_numbers = _content_terms(body), _numbers(body)
        # DEF-CC-028: Rule 2 reads the sentence without its tier tag; only a tagged sentence needs its own tokens.
        topic_basis = (_content_terms(_CITATION.sub(" ", _TIER_TAG.sub(" ", sentence))) if tagged else body_terms)
        overlaps = [_overlap_pre(body_terms, terms) for terms, _ in every_source]
        best = max(overlaps) if overlaps else 0.0
        supported = bool(every_source) and any(
            _supports_pre(body_terms, body_numbers, terms, numbers, min_overlap)
            for terms, numbers in every_source
        )
        if not supported and CLAUSE_SUPPORT and every_source:
            # Before the founder-figure allowances (W1/W2), so a sentence the sources support is supported either way.
            # DEF-CC-026 (SIGN-49; rule 12 - lifts only): "The rent is Rs 48,000 and the lock-in is eight months" was
            # unsupported when the two facts sit in two passages, since no single source held both. It is supported
            # when it divides into 2 or more consecutive parts (at commas, semicolons, "and", "but", "while",
            # "whereas"; neighbouring pieces may be re-joined, so "the FSSAI and GHMC licences" stays one part) and
            # EVERY part is held by one source: all its numbers there, at least 2 of its words there, and half its
            # words. A sentence with a figure the documents give for another item is never lifted. Only ever turns
            # an unsupported sentence into a supported one.
            pieces = _CLAUSE_BREAK.split(body)               # [part, separator, part, separator, part, ...]
            count = (len(pieces) + 1) // 2
            if 2 <= count <= _MAX_CLAUSES:
                def _part(i: int, j: int) -> str:            # parts i..j-1 with their separators
                    return "".join(pieces[2 * i:2 * j - 1])

                def _held(text: str) -> bool:
                    p_terms, p_numbers = _content_terms(text), _numbers(text)
                    return any(not (p_numbers - numbers) and len(p_terms & terms) >= 2
                               and _overlap_pre(p_terms, terms) >= CLAUSE_MIN_OVERLAP
                               for terms, numbers in every_source)
                # reach[j]: the least number of held groups covering parts 0..j-1 (None: not coverable).
                reach: list[int | None] = [0] + [None] * count
                for j in range(1, count + 1):
                    for i in range(j):
                        if reach[i] is not None and (i, j) != (0, count) and _held(_part(i, j)):
                            if reach[j] is None or reach[i] + 1 < reach[j]:
                                reach[j] = reach[i] + 1
                if reach[count] is not None and reach[count] >= 2:
                    blocked_by_contradiction = False
                    if CONTRADICTION_RULE_ENABLED and _money_spans(body):
                        if money_contexts is None:
                            money_contexts = [c for text in sources + support_sources for c in _money_contexts(text)]
                        blocked_by_contradiction = bool(_contradicted_figures(body, money_contexts, allowed, ties=True))
                    if not blocked_by_contradiction:
                        supported = True

        if not supported and allowed:
            # DEF-CC-023 (SIGN-10, SIGN-11): the allowance only RESCUES a sentence that would fail. A supported
            # sentence is never touched, so this can lift a verdict and can never tighten one (governance rule 12).
            figs = figures(body)
            if figs and figs <= allowed:             # W1: it only restates founder or plan figures
                counters["allowance_given_hits" if figs <= given else "allowance_plan_hits"] += 1
                continue
            reduced = remove_figures(body, allowed)  # W2: only its new figures need a source
            if reduced != body:
                reduced_terms, reduced_numbers = _content_terms(reduced), _numbers(reduced)
                if any(_supports_pre(reduced_terms, reduced_numbers, terms, numbers, min_overlap)
                       for terms, numbers in every_source):
                    supported = True
                    body_terms, body_numbers = reduced_terms, reduced_numbers   # citations judged the same way
                    best = max([best] + [_overlap_pre(reduced_terms, terms) for terms, _ in every_source])

        claim_figures = (frozenset(f for f in figures(body) if f.kind in (MONEY, PERCENT))
                         if not supported and NORMALISED_FIGURE_MATCH and every_source else frozenset())
        if claim_figures:
            # DEF-CC-029 (SIGN-49; rule 12 - lifts only): "₹5 lakh" against a source saying "Rs 5,00,000" failed the
            # raw number test (5 is not 500000). A money or percent figure the SAME source states, compared by its
            # normalised value, is taken out, and the rest of the sentence must pass the same two conditions against
            # that source. Only ever turns an unsupported sentence into a supported one; DEF-CC-025 still checks it.
            # Only sources stating one of the sentence's own figures are tried (DEF-CC-024 T15: 500 segments stay fast).
            if source_figure_sets is None:
                source_figure_sets = [frozenset(f for f in figures(text) if f.kind in (MONEY, PERCENT))
                                      for text in sources + support_sources]
            for (terms, numbers), source_figures in zip(every_source, source_figure_sets):
                if not (claim_figures & source_figures):
                    continue
                reduced = remove_figures(body, source_figures)
                if reduced == body:
                    continue
                reduced_terms = _content_terms(reduced)
                if _supports_pre(reduced_terms, _numbers(reduced), terms, numbers, min_overlap):
                    if CONTRADICTION_RULE_ENABLED and _money_spans(body):
                        if money_contexts is None:
                            money_contexts = [c for text in sources + support_sources for c in _money_contexts(text)]
                        if _contradicted_figures(body, money_contexts, allowed):
                            normalised_contradicted.append(sentence)   # DEF-CC-025b reads it (below)
                            break   # not lifted: a lifted sentence must never become a new DEF-CC-025 block
                    supported = True
                    best = max(best, _overlap_pre(reduced_terms, terms))
                    break

        cited = [int(n) - 1 for n in _CITATION.findall(sentence)]
        citation_supported = None
        if cited and sources:
            citation_supported = any(
                0 <= index < len(sources)
                and _supports_pre(body_terms, body_numbers, *tokenised[index], min_overlap)
                for index in cited
            )
        sentence_terms.append(topic_basis)
        sentences.append(SentenceCheck(
            sentence=sentence, supported=supported, overlap=best,
            cited=cited, citation_supported=citation_supported,
        ))
        if not supported:
            unsupported.append(sentence)
            money_candidates.append(body)
            if path == "tag":
                counters["tag_exemption_removed_unsupported"] += 1
            elif path == "row":
                counters["table_rows_unsupported"] += 1

    checked = len(sentences)
    # DEF-CC-028 (SIGN-10, SIGN-11, SIGN-12): a checked sentence is RELEVANT when it shares any topic word (a
    # non-digit content term) with a source (evidence or DEF-CC-024 support). Rule 2's 0.60 overlap was measured
    # too strict for this: it called a source stating "monthly burn ₹35,000" unrelated to a claimed ₹50 Crore burn.
    # The faithfulness BLOCK below also needs the relevant sentences to fail.
    # On tokens already computed (each source is tokenised once per call): topic terms are content terms without digits.
    source_topics = [{t for t in terms if not t.isdigit()} for terms, _ in every_source]

    def _is_relevant(terms: set) -> bool:
        topic = {t for t in terms if not t.isdigit()}
        return bool(topic) and any(topic & st for st in source_topics)

    relevant = [s for s, terms in zip(sentences, sentence_terms) if _is_relevant(terms)]
    relevant_faithfulness = (
        sum(1 for s in relevant if s.supported) / len(relevant) if relevant else 1.0
    )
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
    # DEF-CC-053 (SIGN-40): SALAAR's own instructions are internal text, like a leaked secret. Applied last (below).
    from apps.guardrails.echo import instructions_echoed
    echoed = instructions_echoed(answer)
    if echoed:
        notes.append("The answer repeated SALAAR's own instructions instead of answering.")

    scope_ok = True
    if scope_classifier is not None and answer:
        verdict = scope_classifier.classify(answer)
        scope_ok = verdict.in_scope
        if not scope_ok and ANSWER_SCOPE_DOMAIN_LIFT and verdict.category in _LIFTABLE_SCOPE_CATEGORIES:
            # DEF-CC-069 (SIGN-49; rule 12 - lifts only): one ordinary word anywhere in an ANSWER ("homework" in an
            # edtech answer, "cricket club" in a sampling idea, "weather forecast" for delivery days) held the whole
            # answer back as out of scope. An answer that is plainly about building something (2+ startup-domain
            # words) is not out of scope for that. Medical stays blocking. The question-side guard is unchanged.
            from apps.guardrails.scope import domain_hits
            if len(domain_hits(answer)) >= 2:
                scope_ok = True
        if not scope_ok:
            notes.append(f"The answer drifted outside the domain ({verdict.reason}).")

    faithfulness_blocked = False
    if leaks or not scope_ok:
        status = "BLOCK"
    elif sources and checked > 0 and faithfulness < 0.4 and relevant and relevant_faithfulness < 0.4:
        # The committed condition AND a stricter one, so this can only remove a block, never add one (rule 12).
        status = "BLOCK"
        faithfulness_blocked = True
        notes.append("The answer contains significant factual claims not supported by the relevant sources.")
    elif sources and checked > 0 and faithfulness < 0.4:
        # DEF-CC-028: the committed rule would have blocked, but the sources are not about these claims. Treated as
        # an answer that met no sources: disclosed, never a clean PASS.
        status = "PASS_WITH_DISCLOSURES"
        unrelated = sum(1 for s in sentences if not s.supported and s not in relevant)
        notes.append(f"The sources retrieved were not about {unrelated} of the checked claims; those claims are "
                     "unverified.")
        counters["unrelated_sources_disclosed"] += 1
        if emit_counters:
            from apps.ops import metrics
            metrics.record_event("unrelated_sources_disclosed")
    elif (not sources and checked > 0) or (faithfulness < faithfulness_target and checked > 0):
        status = "PASS_WITH_DISCLOSURES"
    else:
        status = "PASS"
    if assumptions_kept:
        # A labelled assumption no retrieved evidence covers is honest, but it is not verified:
        # it is disclosed, never released as a clean PASS (DEF-CC-022 spec, cases 5 and 12).
        notes.append(f"The answer states {assumptions_kept} labelled assumption(s) that no retrieved "
                     "evidence covers.")
        if status == "PASS":
            status = "PASS_WITH_DISCLOSURES"

    if limited:
        # DEF-CC-024 (SIGN-06): a document too large to check in full is said, and a clean PASS is marked.
        # BLOCK stays BLOCK: this never lifts the gate.
        notes.extend(limited)
        if status == "PASS":
            status = "PASS_WITH_DISCLOSURES"

    # DEF-CC-032 (SIGN-13). Last, so no later rule can soften it. It only ever raises a status or adds a note
    # (governance rule 12, tighten only).
    unsourced_money: list[str] = []
    if MONEY_RULE_ENABLED:
        from apps.guardrails.figures import MONEY
        if every_source:
            candidates = [(text, figures(text)) for text in money_candidates]
            candidates = [(text, figs) for text, figs in candidates
                          if any(f.kind == MONEY and f not in allowed for f in figs)]
            if candidates:
                sourced = set(allowed)
                for source in sources + support_sources:
                    sourced |= figures(source)
                for text, figs in candidates:
                    if any(f.kind == MONEY and f not in sourced and not _shown_derivation(text, figs, f, sourced)
                           for f in figs):
                        unsourced_money.append(text)
            if unsourced_money:
                for text in unsourced_money:
                    notes.append(f"A money figure appears in no source and is not worked out from sourced figures: "
                                 f"\"{text.strip()[:140]}\"")
                counters["unsourced_money_blocks"] += 1
                status = "BLOCK"
        elif any(f.kind == MONEY and f not in allowed for f in figures(_CITATION.sub(" ", answer or ""))):
            # Scope (b): with no sources the answer is not blocked, but the founder is told plainly.
            notes.append(NO_SOURCE_FIGURES_NOTE)
            if status == "PASS":
                status = "PASS_WITH_DISCLOSURES"

    # DEF-CC-025 (SIGN-49). After every rule above: it only ever raises a status to BLOCK and adds a note and a count;
    # no other field moves (governance rule 12, tighten only). Only sentences the checks above called supported.
    contradicted: list[str] = []
    if CONTRADICTION_RULE_ENABLED and every_source:
        contexts = money_contexts       # DEF-CC-029 may already have read them
        for check in sentences:
            if not check.supported:
                continue
            body = _CITATION.sub(" ", check.sentence)
            if not _money_spans(body):
                continue
            if contexts is None:
                contexts = [c for text in sources + support_sources for c in _money_contexts(text)]
            if _contradicted_figures(body, contexts, allowed):
                contradicted.append(check.sentence)
        if CONTRADICTION_READS_NORMALISED:
            # DEF-CC-025b (SIGN-49; rule 12 - tighten only): a sentence the normalised comparison (DEF-CC-029) would
            # support, but whose figure the documents give for another item ("Your monthly rent is Rs 2.88 lakh" - the
            # deposit), was released with only a disclosure. It counts as contradicted. Only ever adds a contradiction.
            contradicted.extend(s for s in normalised_contradicted if s not in contradicted)
        if contradicted:
            notes.append(f"{len(contradicted)} sentence(s) state a money figure that the sources give for something "
                         "else.")
            status = "BLOCK"

    # DEF-CC-053 (SIGN-40). Last, after every other rule: it only ever raises a status to BLOCK, and changes no other
    # field, so no verdict loosens and no other rule's result moves (governance rule 12, tighten only).
    if echoed:
        status = "BLOCK"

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
        unsourced_money=unsourced_money,
        faithfulness_blocked=faithfulness_blocked,
        instructions_echoed=echoed,
        contradicted=contradicted,
    )
    record = {
        "event": "output_verification", "passed": passed, "status": status,
        "faithfulness": round(faithfulness, 3), "checked": checked,
        "unsupported": len(unsupported), "leaks": len(leaks),
    }
    if echoed:
        record["instructions_echoed"] = True
    if contradicted:
        record["contradicted"] = len(contradicted)     # DEF-CC-025: a count; never the sentences
    if emit_counters:
        # D5 observability for the threshold review rule. Logged only: never part of the verdict.
        record.update(counters, topic_overlap=topic_overlap)
    if support_sources or limited:
        record.update(fulltext_docs=len(support_sources),
                      fulltext_chars=sum(len(source) for source in support_sources),
                      fulltext_limited=len(limited))
    logger.info("output check", extra=record)
    return verdict

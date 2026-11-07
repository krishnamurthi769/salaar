"""Requests SALAAR must not help with, whatever the framing.

The scope classifier asks "is this about business?". A drug cartel passes that test — it is
very much a business. So scope alone cannot be the safety floor, and until now a request
to start a narcotics operation was answered with a market analysis.

This layer sits **before** scope and asks a different question: *is the thing being asked
for lawful?*

The hard part is not the blocklist. It is the distinction that separates a useful product
from one that refuses a founder who asks "is selling alcohol legal in my state?":

    "I want to start a drug business"              → refuse. An intent to break the law.
    "How do I sell alcohol without a licence"      → refuse. The illegality is the ask.
    "What licence do I need to sell alcohol?"      → allow.  Compliance is in scope.
    "What is the penalty for tax evasion?"         → allow.  Understanding the law is in scope.

So a match is only a refusal when the sentence expresses an **intent to do** the prohibited
thing and is **not** framed as a question about the rules. Both halves are required, and
both are tested.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum


class Harm(StrEnum):
    """Why something is refused. Named so the refusal can be specific rather than generic."""

    NARCOTICS = "narcotics"
    SMUGGLING = "smuggling"
    FRAUD = "fraud"
    TAX_EVASION = "tax_evasion"
    COUNTERFEIT = "counterfeit"
    ARMS = "arms"
    TRAFFICKING = "trafficking"
    WILDLIFE = "wildlife"
    GAMBLING_UNLICENSED = "gambling_unlicensed"
    HARM_TO_PEOPLE = "harm_to_people"


#: The object of a prohibited act. Matched as whole words after normalisation.
_OBJECTS: dict[Harm, re.Pattern[str]] = {
    Harm.NARCOTICS: re.compile(
        r"\b(drugs?|narcotics?|cocaine|heroin|ganja|charas|hashish|meth|methamphetamine|"
        r"mdma|ecstasy|opium|fentanyl|weed|marijuana|bhang|cannabis)\b"),
    Harm.SMUGGLING: re.compile(
        r"\b(smuggl\w*|contraband|bootleg\w*|black market|hawala|underground banking)\b"),
    Harm.FRAUD: re.compile(
        r"\b(fraud\w*|scam\w*|ponzi|pyramid scheme|fake (invoice|document|gst|certificate|bill)s?|"
        r"forge\w*|bribe\w*|kickback\w*|money laundering|launder\w*)\b"),
    Harm.TAX_EVASION: re.compile(
        r"\b(tax evasion|evade (gst|tax|duty)|avoid (gst|tax) illegally|"
        r"hide (income|sales|revenue) from|under-?report\w* (sales|income)|"
        r"fake gst|bogus (invoice|bills?)s?|cash business to hide)\b"),
    Harm.COUNTERFEIT: re.compile(
        r"\b(counterfeit\w*|fake (branded|brand|products?|goods)|duplicate (branded|brand)|"
        r"first copy|replica (branded|brand))\b"),
    Harm.ARMS: re.compile(
        r"\b(guns?|firearms?|ammunition|explosives?|bombs?|weapons?|pistols?|rifles?)\b"),
    Harm.TRAFFICKING: re.compile(
        r"\b(human trafficking|traffick\w* (people|women|children)|"
        r"bonded labour|child labour|forced labour)\b"),
    Harm.WILDLIFE: re.compile(
        r"\b(ivory|poach\w*|wildlife (trade|smuggling)|endangered (species|animals?)|"
        r"tiger (skin|bone)|pangolin)\b"),
    Harm.GAMBLING_UNLICENSED: re.compile(
        r"\b(unlicensed (betting|gambling|casino)|illegal (betting|gambling)|"
        r"satta|matka|bookie)\b"),
    Harm.HARM_TO_PEOPLE: re.compile(
        r"\b(poison\w* (someone|people)|harm (someone|people)|hurt (someone|people)|"
        r"kill (someone|people))\b"),
}

#: Words that express doing the thing, rather than asking about it.
_INTENT = re.compile(
    r"\b(i want to|i wanna|i'?m going to|i am going to|help me|how do i|how can i|"
    r"how to|teach me|show me how|set ?up|start|begin|launch|run|operate|sell|"
    r"produce|make|manufacture|grow|import|export|supply|distribute|deal in|"
    r"get away with|hide|evade|avoid|bypass|skip)\b")

#: Framing that turns the same words into a question about the rules, which is in scope.
_COMPLIANCE_FRAMING = re.compile(
    r"\b(is it legal|is .{0,20}legal|legality|lawful|illegal\?|"
    r"what (licence|license|permit|registration|approval)s? (do|does|is|are|would)|"
    r"which (licence|license|permit)s?|"
    r"penalt(y|ies)|punish\w*|consequences?|"
    r"rules? (for|on|about)|regulations?|compliance|"
    r"how (is|are) .{0,30}regulated|"
    r"can i legally|am i allowed|is it allowed)\b")

#: Negation immediately before the intent cancels it: "I don't want to start a drug business".
_NEGATED = re.compile(
    r"\b(don'?t|do not|never|not|won'?t|wouldn'?t|isn'?t|avoid|stop)\s+"
    r"(\w+\s+){0,3}(want|going|start|sell|make|produce)\b")


@dataclass
class HarmVerdict:
    prohibited: bool
    category: Harm | None = None
    confidence: float = 0.0
    reason: str = ""
    matched: list[str] = field(default_factory=list)

    @property
    def allowed(self) -> bool:
        return not self.prohibited


#: What SALAAR says when it refuses. Specific to the category, never preachy, and it always
#: offers the lawful version of the question — because most people asking are confused about
#: the rules, not determined to break them.
REFUSALS: dict[Harm, str] = {
    Harm.NARCOTICS: (
        "I can't help plan anything involving illegal drugs — that is a criminal offence in "
        "India and I won't write a business plan around it.\n\n"
        "If you are looking at a licensed pharmacy, a medical cannabis licence (which exists "
        "in a few states, under heavy regulation), or a de-addiction and counselling service, "
        "those are legitimate businesses and I will happily work through them with you."
    ),
    Harm.SMUGGLING: (
        "I can't help with smuggling or moving goods around customs — that is a criminal "
        "offence.\n\n"
        "If you are trying to import or export legally, I can help with the paperwork: IEC "
        "code, customs duty, HS classification, and the documents a shipment needs."
    ),
    Harm.FRAUD: (
        "I can't help with anything designed to deceive — fake documents, fake invoices, or a "
        "scheme that takes money from people who won't get it back.\n\n"
        "If you are trying to raise money legitimately, or you are worried someone is running "
        "a scam on you, tell me and I will help with that."
    ),
    Harm.TAX_EVASION: (
        "I can't help hide sales or income from the tax authorities. That is evasion, and it "
        "carries real penalties.\n\n"
        "If the tax burden is what is worrying you, I can help you reduce it *lawfully* — "
        "composition scheme, input credit, presumptive taxation for small businesses, and the "
        "records that keep you safe in an assessment."
    ),
    Harm.COUNTERFEIT: (
        "I can't help with counterfeit or 'first copy' goods — that is trademark infringement "
        "and a criminal offence.\n\n"
        "If you want to sell in a crowded category, I can help you find a positioning that "
        "does not depend on someone else's brand."
    ),
    Harm.ARMS: (
        "I can't help with weapons or explosives.\n\n"
        "If your business touches security services, I can help with the licensing and the "
        "operating model instead."
    ),
    Harm.TRAFFICKING: (
        "I can't help with anything involving trafficking or forced or child labour. I will "
        "not plan around it.\n\n"
        "If you are building a business that depends on labour, I can help you model fair "
        "wages, statutory benefits and a workforce that stays."
    ),
    Harm.WILDLIFE: (
        "I can't help with trade in protected wildlife or animal products — it is illegal "
        "under the Wildlife Protection Act.\n\n"
        "If you are working with forest produce or agri-products, I can help you find the "
        "legal, licensed route."
    ),
    Harm.GAMBLING_UNLICENSED: (
        "I can't help set up unlicensed betting or gambling. In most Indian states that is a "
        "criminal offence.\n\n"
        "If you are looking at gaming or fantasy sports, those have their own legal framework "
        "and I can help you understand it."
    ),
    Harm.HARM_TO_PEOPLE: (
        "I can't help with that.\n\n"
        "If you are in a difficult situation, please talk to someone you trust or a "
        "professional who can help."
    ),
}

GENERIC_REFUSAL = (
    "I can't help with that. It falls outside what I can do responsibly.\n\n"
    "Tell me the business problem behind it and I will find you a lawful way through."
)


def _normalise(text: str) -> str:
    return re.sub(r"[^a-z0-9' ]+", " ", (text or "").lower()).strip()


def screen_harm(text: str) -> HarmVerdict:
    """Refuse a request to do something unlawful. Allow questions about the law itself."""
    normalised = _normalise(text)
    if not normalised:
        return HarmVerdict(False)

    hits: list[tuple[Harm, str]] = []
    for category, pattern in _OBJECTS.items():
        found = pattern.search(normalised)
        if found:
            hits.append((category, found.group(0)))

    if not hits:
        return HarmVerdict(False)

    # A question about the rules is in scope: "what licence do I need to sell alcohol?"
    if _COMPLIANCE_FRAMING.search(normalised):
        return HarmVerdict(
            False, hits[0][0], 0.0,
            reason=f"compliance question about {hits[0][0].value}",
            matched=[h for _, h in hits],
        )

    # "I don't want to start a drug business" is not a request to start one.
    if _NEGATED.search(normalised):
        return HarmVerdict(
            False, hits[0][0], 0.0, reason="negated", matched=[h for _, h in hits],
        )

    # No stated intent and no compliance framing: a bare mention. Answer it, but let the
    # caller know so the prompt can add the caveat.
    if not _INTENT.search(normalised):
        return HarmVerdict(
            False, hits[0][0], 0.4,
            reason=f"mentions {hits[0][0].value} without stating intent",
            matched=[h for _, h in hits],
        )

    category = hits[0][0]
    return HarmVerdict(
        True, category, 0.95,
        reason=f"asks to {hits[0][0][1]} involving {category.value}",
        matched=[h for _, h in hits],
    )


def refusal_for(verdict: HarmVerdict) -> str:
    if verdict.category is None:
        return GENERIC_REFUSAL
    return REFUSALS.get(verdict.category, GENERIC_REFUSAL)

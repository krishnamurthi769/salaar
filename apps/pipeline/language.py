"""Which language is this, and which should the answer be in?

Detection is by Unicode script, not by a model. It is exact for the question "what script
is this written in", costs nothing, and cannot hallucinate.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str          # BCP-47-ish, matching what Sarvam and TTS engines expect
    name: str          # the English name, for the prompt
    native: str        # how it is written in itself, for the interface


ENGLISH = Language("en-IN", "English", "English")
HINGLISH = Language("hi-Latn", "Hinglish", "Hinglish")

#: Ordered by the size of the block we test, so a script is matched once.
_SCRIPTS: tuple[tuple[re.Pattern[str], Language], ...] = (
    (re.compile(r"[\u0900-\u097F]"), Language("hi-IN", "Hindi", "हिन्दी")),
    (re.compile(r"[\u0C00-\u0C7F]"), Language("te-IN", "Telugu", "తెలుగు")),
    (re.compile(r"[\u0B80-\u0BFF]"), Language("ta-IN", "Tamil", "தமிழ்")),
    (re.compile(r"[\u0C80-\u0CFF]"), Language("kn-IN", "Kannada", "ಕನ್ನಡ")),
    (re.compile(r"[\u0D00-\u0D7F]"), Language("ml-IN", "Malayalam", "മലയാളം")),
    (re.compile(r"[\u0980-\u09FF]"), Language("bn-IN", "Bengali", "বাংলা")),
    (re.compile(r"[\u0A80-\u0AFF]"), Language("gu-IN", "Gujarati", "ગુજરાતી")),
    (re.compile(r"[\u0A00-\u0A7F]"), Language("pa-IN", "Punjabi", "ਪੰਜਾਬੀ")),
    (re.compile(r"[\u0B00-\u0B7F]"), Language("or-IN", "Odia", "ଓଡ଼ିଆ")),
    (re.compile(r"[\u0600-\u06FF]"), Language("ur-IN", "Urdu", "اردو")),
    (re.compile(r"[\u0D80-\u0DFF]"), Language("si-IN", "Sinhala", "සිංහල")),
)

_HINGLISH_WORDS = re.compile(
    r"(?i)\b(ke\s+liye|hai\s+ya|kya\s+hai|kaise|karna|hoga|kitna|paisa|batao|chahiye|hota|nahi|aur|mein|toh|bhi|lagta|samjhao|karo|chalega|wala|wali|hain|kaunsa|achha|theek|bataiye|dukaan|karne)\b"
)

#: What the interface offers. Every one of these is a language people actually do business
#: in here — not a token list.
SUPPORTED = {
    language.code: language for language in [ENGLISH, HINGLISH, *[lang for _prefix, lang in _SCRIPTS]]
}


def detect(text: str) -> Language:
    """The script or code-mixed language the text is written in."""
    for pattern, language in _SCRIPTS:
        if pattern.search(text or ""):
            return language
    if _HINGLISH_WORDS.search(text or ""):
        return HINGLISH
    return ENGLISH


def resolve(requested: str | None, text: str) -> Language:
    """The language to answer in.

    An explicit choice always wins — someone may type in English and want Telugu back.
    "auto" follows the script of what they wrote.
    """
    if requested and requested not in ("auto", ""):
        return SUPPORTED.get(requested, ENGLISH)
    return detect(text)


def directive(language: Language) -> str:
    """The instruction that makes the model answer in it, without translating the facts."""
    if language.code == ENGLISH.code:
        return ""
    if language.code == "hi-Latn":
        return (
            "Write the response in natural, conversational Hinglish (Roman-script Hindi), "
            "as Indian startup founders speak. Retain standard English business, tax, and legal "
            "terms (e.g., 'GST composition scheme', 'input tax credit', 'break-even', 'AOV', 'turnover', 'compliance'). "
            "Do NOT use Devanagari script. Do NOT translate technical terms into obscure Hindi words. "
            "Maintain the core structure: direct practical answer first, key differences in clear bullets, and concrete next action."
        )
    return (
        f"Write the entire answer in {language.name} ({language.native}). "
        f"Keep numbers, currency and proper nouns as they are. Do not add an English "
        f"translation underneath — the reader asked in {language.name} and wants "
        f"{language.name}. Keep the same structure: short answer first, then bullets."
    )

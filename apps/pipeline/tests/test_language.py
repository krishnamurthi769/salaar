"""Answer in the language the person reads.

SALAAR was English-only. For a product meant for every Indian — a shop owner in Warangal,
a student in Guntur, a finance team in Mumbai — that is the biggest gap, and it is exactly
where Sarvam leads.
"""
from django.test import TestCase

from apps.pipeline.context import build_messages
from apps.pipeline.intent import analyze
from apps.pipeline.language import ENGLISH, SUPPORTED, detect, directive, resolve


class Detection(TestCase):
    def test_each_script_is_recognised(self):
        cases = {
            "నా టీ షాప్ ఎక్కడ మొదలు పెట్టాలి": "te-IN",
            "मेरी चाय की दुकान कहाँ शुरू करूँ": "hi-IN",
            "என் கடையை எங்கு தொடங்குவது": "ta-IN",
            "ನನ್ನ ಅಂಗಡಿ ಎಲ್ಲಿ ಪ್ರಾರಂಭಿಸಬೇಕು": "kn-IN",
            "എന്റെ കട എവിടെ തുടങ്ങണം": "ml-IN",
            "আমার দোকান কোথায় শুরু করব": "bn-IN",
            "મારી દુકાન ક્યાં શરૂ કરું": "gu-IN",
        }
        for text, expected in cases.items():
            assert detect(text).code == expected, text

    def test_english_is_the_honest_default(self):
        assert detect("Where should I start my tea shop").code == "en-IN"
        assert detect("").code == "en-IN"

    def test_romanised_hindi_resolves_to_hinglish(self):
        """Code-mixed Latin script with Hindi roots resolves to hi-Latn,
        while explicit choice still takes precedence."""
        assert detect("kitna paisa lagega").code == "hi-Latn"
        assert resolve("hi-IN", "kitna paisa lagega").code == "hi-IN"

    def test_an_explicit_choice_beats_the_script(self):
        """Someone may type English and want Telugu back."""
        assert resolve("te-IN", "Where do I start?").code == "te-IN"
        assert resolve("auto", "मेरी दुकान").code == "hi-IN"
        assert resolve(None, "plain english").code == "en-IN"


class Directive(TestCase):
    def test_english_needs_no_instruction(self):
        assert directive(ENGLISH) == ""

    def test_another_language_is_named_with_its_own_script(self):
        telugu = SUPPORTED["te-IN"]
        text = directive(telugu)
        assert "Telugu" in text and "తెలుగు" in text

    def test_it_forbids_a_translation_underneath(self):
        """A Telugu reader asked in Telugu wants Telugu, not Telugu then English."""
        assert "Do not add an English" in directive(SUPPORTED["hi-IN"])

    def test_it_protects_numbers_and_names(self):
        assert "numbers" in directive(SUPPORTED["ta-IN"]).lower()

    def test_the_instruction_reaches_the_writer(self):
        messages = build_messages(question="q", evidence=[],
                                  language=directive(SUPPORTED["hi-IN"]))
        assert "Hindi" in messages[0].content


class Intent(TestCase):
    def test_the_language_travels_with_the_intent(self):
        assert analyze("मेरी चाय की दुकान").language == "hi-IN"
        assert analyze("my tea shop").language == "en-IN"
        assert analyze("my tea shop", language="ta-IN").language == "ta-IN"

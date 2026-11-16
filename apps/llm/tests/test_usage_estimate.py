"""DEF-CC-018 v0.3 amendment 1 (SIGN-15): a script-aware token estimate, used only when a provider reports no usage.

Characters per token differ by script: English runs about 4, Indic scripts far fewer. One divisor for every language
under-counts Indic text, so the estimate counts characters per script, each with its own ratio from settings
(`USAGE_ESTIMATE_CHARS_PER_TOKEN`). Spaces, digits and punctuation belong to the script around them, so a Hindi
sentence is counted wholly at the Devanagari ratio.
"""
import math

import pytest

from apps.llm.usage import estimate_tokens, script_counts

RATIOS = {"latin": 4.0, "devanagari": 1.5, "bengali": 1.5, "gurmukhi": 1.5, "gujarati": 1.5, "odia": 1.5,
          "tamil": 1.5, "telugu": 1.5, "kannada": 1.5, "malayalam": 1.5, "other": 2.0}


@pytest.fixture(autouse=True)
def _ratios(settings):
    settings.USAGE_ESTIMATE_CHARS_PER_TOKEN = dict(RATIOS)


def test_english_is_counted_at_the_latin_ratio():
    text = "The rent is 18000 rupees a month."
    assert script_counts(text) == {"latin": len(text)}
    assert estimate_tokens(text) == math.ceil(len(text) / 4.0)


@pytest.mark.parametrize("text, script", [
    ("किराया हर महीने 18000 रुपये है।", "devanagari"),
    ("வாடகை மாதம் 18000 ரூபாய்.", "tamil"),
    ("అద్దె నెలకు 18000 రూపాయలు.", "telugu"),
    ("ভাড়া মাসে ১৮০০০ টাকা।", "bengali"),
    ("ಬಾಡಿಗೆ ತಿಂಗಳಿಗೆ 18000 ರೂಪಾಯಿ.", "kannada"),
])
def test_indic_text_with_its_spaces_digits_and_punctuation_is_counted_at_its_script_ratio(text, script):
    assert script_counts(text) == {script: len(text)}
    assert estimate_tokens(text) == math.ceil(len(text) / 1.5)


def test_the_indic_estimate_is_higher_than_characters_divided_by_four():
    hindi = "किराया हर महीने 18000 रुपये है और रखरखाव 2500 रुपये है।"
    assert estimate_tokens(hindi) > math.ceil(len(hindi) / 4.0) * 2


def test_mixed_text_counts_each_run_at_its_own_ratio():
    text = "Rent: किराया"          # "Rent: " is Latin, then a Devanagari run
    assert script_counts(text) == {"latin": 6, "devanagari": 6}
    assert estimate_tokens(text) == math.ceil(6 / 4.0 + 6 / 1.5)


def test_a_script_without_its_own_ratio_uses_the_cautious_default():
    text = "你好世界"
    assert script_counts(text) == {"other": 4}
    assert estimate_tokens(text) == math.ceil(4 / 2.0)


def test_text_of_only_digits_and_punctuation_counts_as_latin():
    assert script_counts("18,000 / 2,500") == {"latin": 14}


def test_empty_text_is_zero_tokens():
    assert estimate_tokens("") == 0
    assert estimate_tokens("   ") >= 0


def test_the_ratios_come_from_settings(settings):
    settings.USAGE_ESTIMATE_CHARS_PER_TOKEN = {**RATIOS, "devanagari": 3.0}
    text = "किराया हर महीने"
    assert estimate_tokens(text) == math.ceil(len(text) / 3.0)


def test_every_indic_script_has_a_ratio_measured_on_sarvam_not_a_starting_value():
    """DEF-CC-018b Part B (SIGN-16): all nine Indic scripts were measured on sarvam-105b with the same paragraph.

    The unverified starting value (1.5) overstated these scripts by 2.2-2.8x. Measured values all fall between
    3.3 and 4.2 characters per token; a value back at a starting guess fails here."""
    from config.settings import base

    measured = {"latin": 4.53, "devanagari": 3.99, "tamil": 4.15, "telugu": 3.43, "bengali": 4.15,
                "gujarati": 3.41, "kannada": 4.15, "malayalam": 3.54, "odia": 3.65, "gurmukhi": 3.30}
    assert {k: base.USAGE_ESTIMATE_CHARS_PER_TOKEN[k] for k in measured} == measured

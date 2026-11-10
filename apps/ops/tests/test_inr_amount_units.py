"""DEF-010b: an Indian-currency unit counts only as a whole word.

`parse_inr_amount` applied the crore multiplier whenever the substring "cr" appeared anywhere
in the text ("in-cr-ease", "des-cr-iption", "a-cr-oss") and the lakh multiplier on "lac"
anywhere ("p-lac-e", "b-lac-k"). A correct sentence like "₹5,03,000 to increase orders"
became ₹5,03,00,00,00,000, the five-lakh-crore figure that blocked a ₹5 lakh plan.
"""
import pytest

from apps.ops.financial_invariants import parse_inr_amount


@pytest.mark.parametrize("text, expected", [
    # Ordinary words containing "cr" must not multiply by a crore.
    ("₹5,03,000 to increase orders", 503_000),
    ("₹50,000 across three months", 50_000),
    ("₹18,000 described below", 18_000),
    ("₹1,20,000 (description: deposit)", 120_000),
    ("₹25,000 for a credit line", 25_000),
    ("₹12,000 for microgreens", 12_000),
    # Ordinary words containing "lac" must not multiply by a lakh.
    ("₹45,000 to place the first order", 45_000),
    ("₹9,000 for black packaging", 9_000),
])
def test_unit_letters_inside_ordinary_words_do_not_scale_the_amount(text, expected):
    assert parse_inr_amount(text) == expected


@pytest.mark.parametrize("text, expected", [
    # Real units still scale, as whole words, in every spelling the parser already supported.
    ("₹2 crore", 20_000_000),
    ("₹2 crores", 20_000_000),
    ("₹1.5 cr", 15_000_000),
    ("₹5 lakh", 500_000),
    ("₹5 lakhs", 500_000),
    ("₹3 lacs", 300_000),
    ("₹3 lac", 300_000),
    ("1.7-2.1 lakh", 210_000),
    ("₹50k", 50_000),
    ("₹1,90,000", 190_000),
])
def test_whole_word_units_still_scale(text, expected):
    assert parse_inr_amount(text) == pytest.approx(expected)

"""DEF-CC-077 (SIGN-49, found in the rebalanced Phase C QA 2026-12-02): a name, tagline or logo does not depend on the
town, so SALAAR answers instead of asking "Which city or area is this in?". Questions that do depend on the place
(competitors, opening a shop) still ask. No model."""
import pytest

from apps.pipeline.intent import analyze


@pytest.mark.parametrize("question", ["Suggest 5 brand names for my snacks brand",
                                      "Give me a tagline for my tea shop",
                                      "Can you suggest a logo idea and a slogan for my bakery?"])
def test_naming_is_answered_without_a_city(question):
    intent = analyze(question)
    assert "location" not in intent.missing and not intent.needs_clarification, intent.missing


@pytest.mark.parametrize("question", ["Who are the competitors for my snacks brand?",
                                      "Suggest 5 brand names and the competitors for my snacks brand",
                                      "I want to open a tea shop"])
def test_questions_that_depend_on_the_place_still_ask(question):
    assert "location" in analyze(question).missing

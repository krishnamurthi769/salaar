"""Clarify like a person, not a form.

The options were fixed strings — the same four for a tea shop, an app and a bakery — and
the location menu offered three metros. That is why it read as a bot: it was printing, not
listening.
"""
from django.test import TestCase

from apps.pipeline.intent import (
    CITIES,
    analyze,
    business_kind,
    options_for_kind,
)


class ContextualClarify(TestCase):
    def test_the_kind_of_business_is_recognised(self):
        cases = {
            "I want to open a tea shop": "food",
            "Should I build an app for students": "app",
            "I am starting a kirana store": "retail",
            "Help me set up a coaching centre": "education",
            "We want to start a dairy farm": "farm",
            "I run a delivery business": "delivery",
            "How do I price my freelance design work": "service",
        }
        for text, expected in cases.items():
            assert business_kind(text) == expected, f"{text!r} should be {expected}"

    def test_the_options_match_the_business(self):
        """A tea shop and an app do not have the same first question."""
        food = options_for_kind("food")
        app = options_for_kind("app")
        assert "Licences, FSSAI and local permissions" in food
        assert "Will people actually use it" in app
        assert not set(food) & set(app)

    def test_the_question_uses_their_own_words(self):
        intent = analyze("I want to open a tea shop in Warangal")
        asked = " ".join(q.text for q in intent.questions)
        assert "tea shop" in asked.lower(), "echo what they said"

    def test_a_named_town_is_not_asked_about_again(self):
        """A founder in Guntur should not be asked which city after naming Guntur."""
        for town in ["Warangal", "Guntur", "Raichur", "Hospet", "Kohima", "Thrissur"]:
            intent = analyze(f"I want to open a shop in {town}")
            ids = [q.id for q in intent.questions]
            assert "location" not in ids, f"{town} was named but still asked for"

    def test_a_place_we_do_not_know_is_asked_for_in_words_not_a_menu(self):
        """Their town will not be in a list of three, so offer typing."""
        intent = analyze("I want to open a tea shop")
        location = next(q for q in intent.questions if q.id == "location")
        assert location.options == [], "no menu of guesses"
        assert "type it" in location.text.lower()

    def test_the_city_list_reaches_tier_3(self):
        """The old list was metros plus one exception."""
        assert len(CITIES) >= 100
        for town in ["warangal", "guntur", "hospet", "kohima", "thrissur", "latur"]:
            assert town in CITIES

    def test_a_vague_request_still_gets_sensible_defaults(self):
        intent = analyze("Help me start a business")
        goal = next(q for q in intent.questions if q.id == "goal")
        assert len(goal.options) == 4
        assert goal.default == goal.options[0]

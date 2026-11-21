"""DEF-CC-045 (SIGN-36): the clarifying question offers options that fit what the person named.

The real failures, seen with the real model: a student's laundry service was offered tutoring options ("students" is an
education word, checked before "service"); a freelance web developer was offered app-founder options ("freelance" never
matched, "website" did); a millet snacks brand got none ("snacks" never matched); an investor backing an agri-tech
startup was offered a farmer's questions.
"""
from django.test import SimpleTestCase

from apps.pipeline.intent import analyze, business_kind, options_for_kind


class ClarifyOptionsFit(SimpleTestCase):
    def test_the_business_mentioned_first_is_the_one_asked_about(self):
        cases = {
            # the real failures
            "Help me test a laundry pickup service for students in my college hostel in Hyderabad: who else does this, "
            "what could go wrong, and a two-week plan to get the first 50 students to try it.": "service",
            "Help me find clients as a freelance web developer in Visakhapatnam: which local businesses need a website "
            "most, and what should I say when I approach them?": "service",
            "I'm launching a millet snacks brand for working professionals. Help me with positioning, a brand "
            "direction and our first 30 days.": "food",
            # more of the people SALAAR is for
            "Help me start a tiffin service for office workers in Pune": "food",
            "I want to build a messaging app for colleges": "app",
            "We make handmade soaps": "making",
            "My sweets shop needs more customers": "food",
            "I am a wedding photographer in Mysuru": "service",
            "Consulting for small factories": "service",
        }
        for text, expected in cases.items():
            self.assertEqual(business_kind(text), expected, text[:70])

    def test_stems_and_plurals_count(self):
        cases = {
            "I am a freelancer": "service", "We do consulting": "service", "Wedding photography": "service",
            "We are manufacturers of bags": "making", "Two shops in Guntur": "retail", "Our apps for farmers": "app",
            "Fresh juices near the college": "food", "Dairy farms near Anand": "farm",
        }
        for text, expected in cases.items():
            self.assertEqual(business_kind(text), expected, text)

    def test_an_investor_is_not_treated_as_the_founder(self):
        for text in ["I'm an angel investor in Bengaluru. Give me a checklist for backing an early-stage agri-tech startup",
                     "I am an investor. Should I invest in a cloud kitchen startup?",
                     "As an angel investor, what should I look for in a food delivery business?"]:
            self.assertEqual(business_kind(text), "investing", text)
        options = options_for_kind("investing")
        self.assertEqual(options, ["What to check in the founders", "How big the market really is",
                                   "The main risks", "What a fair deal looks like"])
        self.assertFalse(set(options) & set(options_for_kind("farm")))

    def test_a_founder_who_mentions_investors_is_still_a_founder(self):
        self.assertEqual(business_kind("Help me pitch my bakery to an angel investor"), "food")
        self.assertEqual(business_kind("How do I raise money from investors for my app?"), "app")

    def test_the_goal_question_shows_the_fitting_options(self):
        intent = analyze("Help me test a laundry pickup service for students in my college hostel in Hyderabad")
        goal = next(q for q in intent.questions if q.id == "goal")
        self.assertNotIn("How to price the course", goal.options)
        self.assertIn("How to get the first few clients", goal.options)

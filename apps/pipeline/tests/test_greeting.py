"""A greeting is not a market question.

"Hi" produced a city menu because a request with no detectable deliverable was defaulted
to market_analysis, and market analysis demands a location. The default did the work of a
detection, and nothing could tell them apart.
"""
from django.test import TestCase

from apps.accounts.models import User
from apps.billing.services import TokenService
from apps.pipeline.intent import analyze, is_social
from apps.pipeline.pipeline import ChatPipeline
from apps.pipeline.planner import build_plan


class SocialTurns(TestCase):
    def test_greetings_are_recognised(self):
        for text in ["Hi", "hi!", "Hello", "hey", "Namaste", "Good morning",
                     "thanks", "Thank you!", "who are you", "what can you do", "help"]:
            assert is_social(text), f"{text!r} should be treated as a social turn"

    def test_real_requests_are_not_mistaken_for_greetings(self):
        for text in ["Hi, analyse the food delivery market in Hyderabad",
                     "Hello, what will a cloud kitchen cost?",
                     "help me plan a 90 day launch for a bakery",
                     "Thanks, now what about pricing?"]:
            assert not is_social(text), f"{text!r} carries a task"

    def test_a_greeting_never_triggers_a_question(self):
        intent = analyze("Hi")
        assert intent.social
        assert intent.needs_clarification is False
        assert intent.questions == []

    def test_a_defaulted_deliverable_never_triggers_a_question(self):
        """The bug in one line: nothing detected must not become 'which city?'"""
        for text in ["Hi", "hello there", "ok", "good morning"]:
            assert analyze(text).questions == [], f"{text!r} must not be interrogated"

    def test_a_real_market_question_still_asks_for_the_city(self):
        """The fix must not remove clarification where it genuinely helps."""
        intent = analyze("Analyse the market for a food delivery startup")
        assert intent.needs_clarification is True
        assert "location" in intent.missing

    def test_a_greeting_gets_its_own_plan_and_no_retrieval(self):
        plan = build_plan(analyze("Hi"), max_tokens=1024)
        assert plan.mode == "greet"
        assert plan.retrieval is False, "an opener should not touch the index"

    def test_the_greeting_reaches_the_user_with_suggestions(self):
        user = User.objects.create_user(email="g@example.com", password="Battery-Horse-42!")
        TokenService.ensure_signup_grant(user)
        events = list(ChatPipeline().run("Hi", owner=user))
        payload = dict(events)["clarify"]
        assert payload["type"] == "greet"
        # Deliberately empty: a menu of example prompts on "hi" reads as a bot. The
        # composer already offers starters underneath.
        assert payload["suggestions"] == []
        assert payload["questions"] == [], "never interrogate a greeting"
        assert "Salaar" in payload["message"]

    def test_the_clarify_payload_names_the_field_the_interface_reads(self):
        """The interface reads `question`; the composer sent `text`, so the question
        itself never rendered — the user saw bare chips with no explanation."""
        from apps.pipeline.composer import clarify

        payload = clarify(analyze("Analyse the market for a food delivery startup"))
        assert payload["questions"], "expected a question"
        for q in payload["questions"]:
            assert q.get("question"), "the interface needs `question`"
            assert q.get("why"), "a menu with no reason reads as a form"

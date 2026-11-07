"""A clarification must resolve, not repeat.

Measured in a browser: a question produced a clarification, and clicking one of its
options produced *another* clarification. The person could never reach an answer.
"""
from django.test import TestCase

from apps.accounts.models import User
from apps.billing.services import TokenService
from apps.pipeline.intent import (
    analyze,
    deliverables_from_clarify_answer,
)
from apps.pipeline.pipeline import ChatPipeline
from apps.pipeline.planner import build_plan


class ClarifyResolves(TestCase):
    def test_each_option_implies_real_work(self):
        """The options are statements of intent, so they must map to deliverables."""
        cases = {
            "Whether this idea is worth pursuing": {"market_analysis", "risk_assessment"},
            "What it will cost to start": {"cost_model"},
            "How to find my first customers": {"go_to_market"},
            "How to raise money for it": {"funding_plan"},
        }
        for option, expected in cases.items():
            assert set(deliverables_from_clarify_answer(option)) == expected, option

    def test_choosing_an_option_selects_agents_instead_of_asking(self):
        intent = analyze("How to find my first customers", answered_clarification=True)
        assert intent.needs_clarification is False
        plan = build_plan(intent, max_tokens=1024)
        assert plan.mode == "answer"
        assert "marketing" in plan.agents, "the option implies marketing work"

    def test_a_reply_to_our_own_question_never_asks_again(self):
        """Whatever we needed, we asked for. Asking again loops forever."""
        for reply in ["Hyderabad", "₹1–5 lakh", "Somewhere else", "Under ₹1 lakh",
                      "What it will cost to start"]:
            intent = analyze(reply, answered_clarification=True)
            assert intent.needs_clarification is False, f"{reply!r} must not be re-asked"

    def test_the_first_question_can_still_clarify(self):
        """The guard must not remove clarification where it genuinely helps."""
        intent = analyze("Analyse the market for a food delivery startup")
        assert intent.needs_clarification is True

    def test_the_pipeline_does_not_loop_through_a_clarification(self):
        """The whole flow, end to end: ask, reply, get an answer."""
        user = User.objects.create_user(email="loop@example.com", password="Battery-Horse-42!")
        TokenService.ensure_signup_grant(user)
        pipeline = ChatPipeline()

        from apps.conversations.services import ensure_conversation
        conversation = ensure_conversation(user=user, opening_message="test")

        first = list(pipeline.run("Analyse the market for a food delivery startup",
                                  owner=user, conversation=conversation))
        assert first[0][0] == "clarify" or any(k == "clarify" for k, _ in first)

        second = list(pipeline.run("How to find my first customers",
                                   owner=user, conversation=conversation))
        kinds = [k for k, _ in second]
        assert "clarify" not in kinds, "the reply must be answered, not questioned again"
        assert "done" in kinds


class GreetingIsNotAMenu(TestCase):
    """Answering "hi" with five example buttons is a menu, not a conversation."""

    def test_a_greeting_offers_no_buttons(self):
        user = User.objects.create_user(email="g2@example.com", password="Battery-Horse-42!")
        TokenService.ensure_signup_grant(user)
        events = list(ChatPipeline().run("hi", owner=user))
        payload = dict(events)["clarify"]
        assert payload["type"] == "greet"
        assert payload["suggestions"] == [], "a greeting must not present a menu"

    def test_it_still_says_something_useful(self):
        user = User.objects.create_user(email="g3@example.com", password="Battery-Horse-42!")
        TokenService.ensure_signup_grant(user)
        payload = dict(list(ChatPipeline().run("hi", owner=user)))["clarify"]
        assert "working on" in payload["message"].lower()
        assert len(payload["message"]) > 60

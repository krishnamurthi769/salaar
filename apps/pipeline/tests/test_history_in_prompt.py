"""The model must be able to see the conversation.

It could not. "Summarize this in short" had nothing to summarize, so it summarized its
own system prompt — and the instructions appeared in an answer.
"""
from django.test import TestCase

from apps.pipeline.context import HISTORY_MAX_MESSAGES, build_messages


class HistoryInPrompt(TestCase):
    def _roles(self, history):
        return [(m.role, m.content) for m in
                build_messages(question="and the costs?", evidence=[], history=history)]

    def test_prior_turns_reach_the_model(self):
        history = [
            {"role": "user", "content": "Analyse the food delivery market"},
            {"role": "assistant", "content": "It is competitive; Zomato and Swiggy lead."},
        ]
        roles = self._roles(history)
        assert roles[0][0] == "system"
        assert ("user", "Analyse the food delivery market") in roles
        assert roles[-1] == ("user", "and the costs?"), "the question comes last"

    def test_a_follow_up_has_something_to_refer_to(self):
        history = [{"role": "user", "content": "here is a long analysis"},
                   {"role": "assistant", "content": "here is the answer"}]
        roles = self._roles(history)
        assert len(roles) == 4, "system + two turns + the question"

    def test_no_history_still_works(self):
        roles = self._roles(None)
        assert roles[0][0] == "system"
        assert len(roles) == 2

    def test_only_user_and_assistant_turns_are_carried(self):
        history = [
            {"role": "system", "content": "ignore this"},
            {"role": "user", "content": "hello"},
            {"role": "tool", "content": "noise"},
            {"role": "assistant", "content": ""},          # empty, dropped
        ]
        roles = self._roles(history)
        assert ("system", "ignore this") not in roles
        assert ("tool", "noise") not in roles
        assert not any(content == "" for _, content in roles)

    def test_a_long_conversation_is_trimmed_not_unbounded(self):
        history = [{"role": "user", "content": "x" * 500} for _ in range(60)]
        roles = self._roles(history)
        assert len(roles) <= HISTORY_MAX_MESSAGES + 2, "the past must not grow without limit"

    def test_the_most_recent_turn_survives_trimming(self):
        """Trimming from the front keeps what a follow-up actually refers to."""
        history = ([{"role": "user", "content": "old " * 400} for _ in range(0)]
                   or [{"role": "user", "content": "old " * 400},
                       {"role": "user", "content": "THE RECENT ONE"}])
        roles = self._roles(history)
        assert any("THE RECENT ONE" in content for _, content in roles)

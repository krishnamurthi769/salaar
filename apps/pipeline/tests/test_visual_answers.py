"""The model must be told it can show, not only tell.

`renderVisual` and a bar-chart renderer existed but nothing ever emitted a visual, so they
were dead code. Visuals now travel as fenced blocks in the answer itself — which works with
any provider, streams naturally, and needs no extra event type.
"""
from django.test import TestCase

from apps.pipeline.context import build_messages


class VisualAnswers(TestCase):
    def _system(self):
        # The prompt is wrapped prose, so a phrase can straddle a line break. Compare on
        # collapsed whitespace or the assertion fails on formatting rather than content.
        text = build_messages(question="What does a chai shop cost?", evidence=[])[0].content
        return " ".join(text.split())

    def test_the_model_is_told_how_to_render_a_visual(self):
        system = self._system()
        for kind in ("cards", "chart", "table", "steps"):
            assert f"```{kind}" in system, f"the {kind} block must be documented"

    def test_it_is_told_when_not_to(self):
        """A chart of two numbers is worse than a sentence."""
        system = self._system()
        assert "at most two visual blocks" in system
        assert "worse than a sentence" in system

    def test_it_is_told_to_explain_the_visual_in_prose(self):
        system = self._system()
        assert "never repeat in prose what the visual already shows" in system

    def test_it_is_told_the_json_must_be_valid(self):
        system = self._system()
        assert "valid JSON only" in system

"""An answer can be the wrong depth. Offer the alternatives after it, not before.

Asking "how detailed do you want this?" before answering is a form. Offering "go deeper"
once there is an answer to react to is how ChatGPT and Claude feel.
"""
from django.test import TestCase

from apps.pipeline.context import build_messages
from apps.pipeline.intent import analyze
from apps.pipeline.planner import DEPTHS, build_plan


class Depth(TestCase):
    def _plan(self, depth):
        return build_plan(analyze("Analyse the market for a food delivery startup"),
                          max_tokens=2048, depth=depth)

    def test_every_depth_is_a_real_difference(self):
        quick, standard, deep, risks = (
            self._plan("quick"), self._plan("standard"), self._plan("deep"), self._plan("risks"))
        assert quick.max_tokens < standard.max_tokens
        assert deep.max_tokens > standard.max_tokens
        assert quick.tier == "fast" and deep.tier == "strong"
        # "Just the risks" is a real depth, not a relabelled "deep": it asks for fewer
        # tokens than a full plan because it answers a narrower question.
        assert risks.max_tokens < deep.max_tokens

    def test_the_depth_reaches_the_writer(self):
        for depth in ("quick", "deep", "risks"):
            messages = build_messages(
                question="q", evidence=[],
                directive=DEPTHS[depth]["directive"])
            assert DEPTHS[depth]["directive"][:40] in messages[0].content, depth

    def test_risks_asks_for_a_table_and_nothing_else(self):
        directive = DEPTHS["risks"]["directive"]
        assert "table" in directive.lower()
        assert "Do not re-explain the idea" in directive

    def test_quick_forbids_the_furniture(self):
        directive = DEPTHS["quick"]["directive"]
        assert "No headings, no visuals" in directive

    def test_an_unknown_depth_is_harmless(self):
        assert self._plan("banana").depth == "standard"
        assert self._plan(None).depth == "standard"

    def test_standard_changes_nothing(self):
        """The default must behave exactly as before, or every existing answer shifts."""
        standard = self._plan("standard")
        plain = build_plan(analyze("Analyse the market for a food delivery startup"),
                           max_tokens=2048)
        assert standard.max_tokens == plain.max_tokens
        assert standard.depth == plain.depth

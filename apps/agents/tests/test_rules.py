"""Rules the user writes, and the one property that makes them safe.

A rule can **restrict** an action. It can never **widen** one. A user who writes "allow
fetching 127.0.0.1" must not thereby reach their own metadata endpoint, because the risk
ladder is still checked underneath.

The other property: when two rules disagree, the strictest wins. Ambiguity resolves toward
asking, never toward acting.
"""
from __future__ import annotations

import pytest

from apps.agents.policy import (
    DEFAULT_RULES,
    Rule,
    RuleDecision,
    describe_rules,
    review,
)
from apps.agents.tools import Decision, Risk, ToolPolicy


class TestMatching:
    def test_a_rule_matches_an_action_in_the_users_words(self):
        rule = Rule("send an email", RuleDecision.ASK)
        assert rule.matches("send an email to the supplier")
        assert not rule.matches("read an email")

    def test_matching_is_whole_word(self):
        """'email' must not fire on 'emailing list' — a substring match would over-trigger
        and quietly block things the user never forbade."""
        rule = Rule("email", RuleDecision.NEVER)
        assert rule.matches("email the customer")
        assert not rule.matches("build an emailing list")

    def test_every_word_of_a_multi_word_rule_must_appear(self):
        rule = Rule("delete files", RuleDecision.NEVER)
        assert rule.matches("delete all files now")
        assert not rule.matches("delete the row")

    def test_punctuation_does_not_defeat_a_match(self):
        rule = Rule("send an email", RuleDecision.ASK)
        assert rule.matches("Send an email, please!")


class TestConflict:
    def test_the_strictest_rule_wins(self):
        rules = [
            Rule("send an email", RuleDecision.ALLOW),
            Rule("send an email", RuleDecision.ASK),
            Rule("send an email", RuleDecision.NEVER),
        ]
        assert review("send an email now", rules, fallback=RuleDecision.ALLOW).decision \
            is RuleDecision.NEVER

    def test_ask_beats_allow(self):
        rules = [
            Rule("send an email", RuleDecision.ALLOW),
            Rule("send an email", RuleDecision.ASK),
        ]
        assert review("send an email", rules, fallback=RuleDecision.ALLOW).decision \
            is RuleDecision.ASK

    def test_no_rule_falls_back_to_the_tool_default(self):
        ruling = review("do something unrelated", DEFAULT_RULES, fallback=RuleDecision.ASK)
        assert ruling.decision is RuleDecision.ASK
        assert ruling.rule is None

    def test_the_ruling_names_the_rule_that_decided(self):
        rules = [Rule("delete", RuleDecision.NEVER, "Never delete anything")]
        ruling = review("delete the folder", rules, fallback=RuleDecision.ALLOW)
        assert ruling.decision is RuleDecision.NEVER
        assert "Never delete anything" in ruling.reason


class TestRulesCannotWiden:
    def test_an_allow_rule_does_not_reach_a_private_url(self):
        """The one property that matters most. A user rule is not a privilege grant."""
        policy = ToolPolicy(
            granted=Risk.READ_ONLY,
            rules=(Rule("fetch 127", RuleDecision.ALLOW, "allow local fetches"),),
        )
        verdict = policy.decide("fetch_url", {"url": "http://127.0.0.1/admin"})
        assert verdict.decision is Decision.ASK, (
            "an allow rule widened the risk ladder — a user rule must only ever tighten"
        )

    def test_an_allow_rule_does_not_reach_a_write_tool(self):
        from apps.agents import tools as module

        module.REGISTRY["_test_write"] = module.Tool(
            name="_test_write", summary="test only", risk=Risk.WORKSPACE_WRITE,
            execute=lambda args, **_: {"ok": True},
            describe=lambda a: "write a file",
        )
        try:
            policy = ToolPolicy(
                granted=Risk.READ_ONLY,
                rules=(Rule("write a file", RuleDecision.ALLOW, "allow writes"),),
            )
            verdict = policy.decide("_test_write", {})
            assert verdict.decision is Decision.DENY
        finally:
            module.REGISTRY.pop("_test_write", None)

    def test_a_never_rule_still_denies_under_a_generous_grant(self):
        policy = ToolPolicy(
            granted=Risk.PROMPT,
            rules=(Rule("search your documents", RuleDecision.NEVER, "never search"),),
        )
        assert policy.decide("search", {"query": "pricing"}).decision is Decision.DENY


class TestThePromptBlock:
    def test_rules_are_shown_to_the_agent_in_plain_words(self):
        """Enforcement is `review()`. But an agent that knows the rules stops proposing
        forbidden actions, which is better than refusing them afterwards."""
        block = describe_rules(list(DEFAULT_RULES))
        assert "ask first" in block
        assert "never do it" in block

    def test_an_empty_rule_set_says_so(self):
        assert "No rules set" in describe_rules([])

    def test_the_defaults_are_conservative(self):
        """A new account should be able to do arithmetic and search, and nothing that
        leaves the workspace or spends money without a yes."""
        by_pattern = {r.pattern: r.decision for r in DEFAULT_RULES}
        assert by_pattern["send an email"] is RuleDecision.ASK
        assert by_pattern["spend money"] is RuleDecision.ASK
        assert by_pattern["delete"] is RuleDecision.NEVER


@pytest.mark.parametrize("action,expected", [
    ("calculate 180*0.35", RuleDecision.ALLOW),
    ("search your documents for \"rent\"", RuleDecision.ALLOW),
    ("send an email to the supplier", RuleDecision.ASK),
    ("delete the old invoices", RuleDecision.NEVER),
])
def test_the_defaults_behave_as_a_reader_would_expect(action, expected):
    assert review(action, list(DEFAULT_RULES), fallback=RuleDecision.ALLOW).decision is expected

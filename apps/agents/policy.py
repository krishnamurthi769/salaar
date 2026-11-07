"""Rules the *user* writes, checked before the agent acts.

The risk ladder in `tools.py` answers "is this tool ever dangerous?". This answers a
different and more useful question: **"is this particular action one my user wants?"**

A founder does not think in terms of `WORKSPACE_WRITE`. They think "never send an email
without asking me", or "reading my documents is fine, don't bother me". So they write a
rule in their own words, and the agent checks it before acting.

Three properties make this safe:

1. **The safest matching rule wins.** If one rule allows an action and another forbids it,
   the answer is *never* — never `allow`, never a coin toss. Ambiguity resolves toward
   asking, not toward acting.
2. **No rule means the tool's own default.** A user who has written nothing gets the
   tool's declared default, not a blanket yes.
3. **Matching is deterministic.** open-dot uses a small model to match an action against
   the rules, which handles fuzzy phrasing but costs a call and cannot be tested. Here the
   match is text, the result is reproducible, and a disagreement is a bug rather than a
   temperature setting.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from enum import StrEnum

logger = logging.getLogger("salaar.policy")


class RuleDecision(StrEnum):
    ALLOW = "allow"     # do it without asking
    ASK = "ask"         # stop and get a yes
    NEVER = "never"     # do not do it, and say why


#: Strictest first. Conflict resolution reads this order, so it can never accidentally
#: prefer the permissive answer.
_SEVERITY = (RuleDecision.NEVER, RuleDecision.ASK, RuleDecision.ALLOW)


@dataclass(frozen=True)
class Rule:
    """One sentence the user wrote: 'when the agent wants to <pattern>, <decision>'."""

    pattern: str
    decision: RuleDecision
    #: Free text the user sees in the rule list, e.g. "never email a customer".
    label: str = ""

    def matches(self, action: str) -> bool:
        """Whole-word match on the pattern, so 'email' does not fire on 'emailing list'."""
        words = [w for w in re.split(r"[^a-z0-9]+", self.pattern.lower()) if w]
        if not words:
            return False
        haystack = f" {re.sub(r'[^a-z0-9]+', ' ', action.lower())} "
        return all(f" {word} " in haystack for word in words)


@dataclass(frozen=True)
class Ruling:
    decision: RuleDecision
    rule: Rule | None
    reason: str


def review(action: str, rules: list[Rule], *, fallback: RuleDecision) -> Ruling:
    """Decide what to do about one pending action.

    `fallback` is the tool's own default, used only when no rule speaks to this action.
    """
    applicable = [rule for rule in rules if rule.matches(action)]
    if not applicable:
        return Ruling(fallback, None, "no rule applies; using the tool's default")

    for severity in _SEVERITY:
        for rule in applicable:
            if rule.decision is severity:
                return Ruling(
                    severity, rule,
                    f"your rule '{rule.label or rule.pattern}' says {severity.value}",
                )

    return Ruling(fallback, None, "no rule applies; using the tool's default")  # pragma: no cover


def describe_rules(rules: list[Rule]) -> str:
    """A block for the prompt, so the agent knows the rules before it proposes anything.

    Showing them is not the enforcement — `review()` is. But an agent that knows the rules
    stops proposing forbidden actions, which is better than refusing them afterwards.
    """
    if not rules:
        return "No rules set. Use the tool's default for every action."
    lines = []
    for rule in rules:
        verb = {
            RuleDecision.ALLOW: "do it without asking",
            RuleDecision.ASK: "ask first",
            RuleDecision.NEVER: "never do it",
        }[rule.decision]
        lines.append(f"- When you want to {rule.pattern}, {verb}.")
    return "\n".join(lines)


# ---------------------------------------------------------------- defaults
#: What a new account starts with. Deliberately conservative: anything that leaves the
#: user's own workspace, or spends money, asks first until they say otherwise.
DEFAULT_RULES: tuple[Rule, ...] = (
    Rule(pattern="send an email", decision=RuleDecision.ASK,
         label="Ask before sending any email"),
    Rule(pattern="message a customer", decision=RuleDecision.ASK,
         label="Ask before messaging a customer"),
    Rule(pattern="spend money", decision=RuleDecision.ASK,
         label="Ask before spending money"),
    Rule(pattern="delete", decision=RuleDecision.NEVER,
         label="Never delete anything"),
    Rule(pattern="share data with a third party", decision=RuleDecision.NEVER,
         label="Never share data outside the workspace"),
)

"""Command Centre item 3, option A (owner-approved 2026-11-18, SIGN-23): the plan's reason, in plain English.

The reason line under the timeline said "Coordinator's reason: Single, bounded question." The rule-based planner
(`build_plan`), not the Coordinator agent, decides, and its reasons were jargon. Now the planner itself writes four
plain-English phrases, the screen labels them "SALAAR's planner:", and only a normal answer plan shows the line (a
greeting or a clarification that carries on into an answer keeps its internal reason off screen).

THIS FILE IS THE LIST OF WHAT A FOUNDER READS. Any change to a planner reason must change ON_SCREEN here, and the
browser test `tests/browser/cc_plan_reason.e2e.mjs` that shows each one.
"""
from __future__ import annotations

import pytest
from django.conf import settings

from apps.pipeline.intent import analyze
from apps.pipeline.planner import build_plan

#: Every reason a founder can read, exactly as it appears after "SALAAR's planner:".
ON_SCREEN = {
    "focused": "This is one clear question, so a focused answer is enough.",
    "fuller": "You asked for several things or gave a budget, so SALAAR prepared a fuller answer.",
    "lookup": "You asked for one detail from your document, so SALAAR read it directly. No specialists were needed.",
    "named": "You named these specialists.",
}

#: Reasons that exist only for plans that are not a normal answer; the screen never shows them.
OFF_SCREEN_MODES = {"greet", "clarify"}

JARGON = ("bounded", "multi-deliverable", "budget-bearing", "intent", "deliverable", "narrow question")


def _plan(text, **kwargs):
    return build_plan(analyze(text), max_tokens=settings.CHAT_DEFAULT_MAX_TOKENS, **kwargs)


def test_a_single_clear_question():
    plan = _plan("What should I check before signing a shop lease?")
    assert plan.mode == "answer"
    assert plan.reason == ON_SCREEN["focused"]


def test_several_things_or_a_budget():
    plan = _plan("Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget "
                 "and give me a 90 day plan")
    assert plan.mode == "answer"
    assert plan.reason == ON_SCREEN["fuller"]


def test_specialists_the_founder_named():
    plan = _plan("What should I check before signing a shop lease?", only_agents=["legal"])
    assert plan.agents == ["legal"]
    assert plan.reason == ON_SCREEN["named"]


def test_a_named_specialist_that_does_not_exist_is_not_called_named():
    plan = _plan("What should I check before signing a shop lease?", only_agents=["astrologer"])
    assert plan.reason != ON_SCREEN["named"]


@pytest.mark.django_db
def test_a_one_detail_lookup_in_a_document():
    """The lookup sentence is written by the pipeline (DEF-CC-041) and reaches the plan event as is."""
    from django.contrib.auth import get_user_model

    from apps.billing.services import TokenService
    from apps.pipeline.tests.test_def_cc_041_lookup import _lease, _run
    from rest_framework.test import APIClient

    user = get_user_model().objects.create_user(email="cc-item3@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(user)
    client = APIClient()
    client.force_authenticate(user=user)
    _router, _orchestrator, events = _run(user, "What's my monthly rent?", attachments=[_lease(client)])
    plan = next(d for e, d in events if e == "plan")
    assert plan["mode"] == "answer"
    assert plan["reason"] == ON_SCREEN["lookup"]


def test_every_phrase_a_founder_can_read_is_plain_english():
    for key, phrase in ON_SCREEN.items():
        lowered = phrase.lower()
        assert not any(word in lowered for word in JARGON), (key, phrase)
        assert phrase.endswith("."), (key, phrase)


def test_greeting_and_clarification_plans_are_not_answer_plans():
    """Their internal reasons stay off screen: the interface shows the reason line only for mode 'answer'."""
    greet = _plan("hi")
    assert greet.mode in OFF_SCREEN_MODES and greet.reason not in ON_SCREEN.values()

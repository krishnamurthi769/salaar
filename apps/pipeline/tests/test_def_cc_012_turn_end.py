"""DEF-CC-012 + DEF-CC-002 (SIGN-49, CC_OPEN_LIST_2026-12-01.md): a turn that ends badly is honest about it.

- However a turn ends (an error, the founder's Stop, a clarifying question, an answer, a block), the account's agents
  are idle afterwards. Before: they were reset only when an answer was released or held back, so after an error or a
  Stop in the middle of the specialists' work the wall showed agents "working" forever.
- Every held-back answer leaves an audit record: its causes and the Critic's rule names, codes and counts only, never
  any answer text. Before: nothing was logged, so a block could not be explained afterwards.
(The page part, "Try again" only when retrying can help, is tests/browser/def_cc_012_try_again.e2e.mjs.)
Fake model only; no paid calls.
"""
import logging

import pytest
from django.contrib.auth import get_user_model

from apps.agents.models_agent import Agent
from apps.agents.services import ensure_default_agents
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline.pipeline import ChatPipeline

PLAN_QUESTION = ("Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget "
                 "and give me a 90 day plan")


@pytest.fixture
def founder(db):
    from apps.billing.services import TokenService
    user = get_user_model().objects.create_user(email="def-cc-012@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(user)
    ensure_default_agents(user)
    return user


def _working(user):
    return Agent.objects.filter(owner=user).exclude(status=Agent.Status.IDLE).count()


def _all_working(user):
    Agent.objects.filter(owner=user).update(status=Agent.Status.WORKING, activity="busy")
    assert _working(user) > 0


def test_after_an_error_no_agent_is_left_working(founder):
    _all_working(founder)                                   # as if the specialists were mid-run when it failed
    router = ModelRouter(providers={"fake": FakeProvider(fail_times=50)})
    events = list(ChatPipeline(router=router, agents_enabled=True, verify_enabled=True)
                  .run(PLAN_QUESTION, owner=founder, skip_clarify=True))
    assert [d for e, d in events if e == "error"], "precondition: the turn failed"
    assert _working(founder) == 0


def test_after_stop_in_the_middle_no_agent_is_left_working(founder, settings):
    settings.CHAT_PROGRESS_INTERVAL_SECONDS = 0
    run = ChatPipeline(router=ModelRouter(providers={"fake": FakeProvider()}), agents_enabled=True,
                       verify_enabled=True).run(PLAN_QUESTION, owner=founder, skip_clarify=True)
    for event, _data in run:
        if event == "step":                                 # the specialists have started
            break
    _all_working(founder)
    run.close()                                             # the founder pressed Stop
    assert _working(founder) == 0


def test_a_normal_answer_still_leaves_them_idle(founder):
    _all_working(founder)
    list(ChatPipeline(router=ModelRouter(providers={"fake": FakeProvider()}), agents_enabled=True)
         .run("What is a cloud kitchen?", owner=founder, skip_clarify=True))
    assert _working(founder) == 0


@pytest.mark.django_db
def test_a_held_back_answer_leaves_an_audit_record_without_its_text(founder, caplog, monkeypatch):
    from types import SimpleNamespace

    import apps.guardrails.critic as critic_mod
    finding = SimpleNamespace(dimension="financial", severity="ERROR", issue="BUDGET_SUM_RECONCILIATION",
                              detail="Sum of budget lines (₹5,20,000) does not match total allocated budget (₹5,00,000)")
    warning = SimpleNamespace(dimension="geography", severity="WARNING", issue="Geo note", detail="x")
    critic = SimpleNamespace(passed=False, verdict=SimpleNamespace(value="BLOCK"), findings=[finding, warning],
                             summary_rationale="test")
    reply = "Spend ₹2,60,000 on the kitchen and ₹2,60,000 on marketing: SECRET-ANSWER-TEXT."
    monkeypatch.setattr(critic_mod.CriticAgent, "evaluate", staticmethod(lambda *a, **k: critic))
    with caplog.at_level(logging.INFO, logger="salaar.pipeline"):
        events = list(ChatPipeline(router=ModelRouter(providers={"fake": FakeProvider(reply=reply)}),
                                   agents_enabled=False, verify_enabled=True)
                      .run(PLAN_QUESTION, owner=founder, skip_clarify=True))
    assert [d for e, d in events if e == "done"][-1]["status"] == "failed_verification"
    records = [r for r in caplog.records if getattr(r, "event", "") == "answer_blocked"]
    assert len(records) == 1
    record = records[0]
    assert record.reasons[0] == "mathematical_contradiction"
    assert record.critic_rules == ["BUDGET_SUM_RECONCILIATION"]            # ERROR findings only
    assert "SECRET-ANSWER-TEXT" not in str(record.__dict__) and "2,60,000" not in str(record.__dict__)
    from apps.ops.metrics import registry
    assert 'salaar_events_total{event="answer_blocked",reason="mathematical_contradiction"}' in registry.render()


@pytest.mark.django_db
def test_a_released_answer_leaves_no_block_record(founder, caplog):
    with caplog.at_level(logging.INFO, logger="salaar.pipeline"):
        list(ChatPipeline(router=ModelRouter(providers={"fake": FakeProvider()}), agents_enabled=False)
             .run("What is a cloud kitchen?", owner=founder, skip_clarify=True))
    assert not [r for r in caplog.records if getattr(r, "event", "") == "answer_blocked"]

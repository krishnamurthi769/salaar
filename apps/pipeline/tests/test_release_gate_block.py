"""Release-gate regression: a grounding BLOCK is never released, even when the Critic passes.

A rejected change once converted exactly this case into PASS_WITH_DISCLOSURES ("Critic passed
all invariants, so release with a disclosure"). Grounding and the Critic are independent gates:
passing one never overrides the other. A second rejected change widened the grounding
`_NOT_A_CLAIM` pattern so that budget/allocation/phase sentences skipped grounding entirely.
These tests pin both rules so neither bypass can come back unnoticed.
"""
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model

QUERY = ("Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget "
         "and give me a 90 day plan")


def _blocking_verdict():
    # Satisfies every condition the removed bypass looked for: no PII leak, in scope.
    payload = {"status": "BLOCK", "passed": False, "faithfulness": 0.1, "checked": 3,
               "unsupported": ["an unsupported claim"], "pii_leaks": [], "scope_ok": True}
    return SimpleNamespace(passed=False, faithfulness=0.1, as_dict=lambda: dict(payload))


def _critic(passed: bool):
    return SimpleNamespace(passed=passed,
                           verdict=SimpleNamespace(value="PASS" if passed else "BLOCK"),
                           findings=[], summary_rationale="test")


def _run(monkeypatch, *, critic_passes: bool, with_conversation: bool = False):
    import apps.guardrails.critic as critic_mod
    import apps.guardrails.output as output_mod
    from apps.billing.services import TokenService
    from apps.conversations.services import ensure_conversation
    from apps.pipeline.pipeline import ChatPipeline

    monkeypatch.setattr(output_mod, "verify", lambda *a, **k: _blocking_verdict())
    monkeypatch.setattr(critic_mod.CriticAgent, "evaluate",
                        staticmethod(lambda *a, **k: _critic(critic_passes)))
    user = get_user_model().objects.create_user(
        email=f"gate-{critic_passes}-{with_conversation}@example.com", password="x")
    TokenService.ensure_signup_grant(user)
    conversation = ensure_conversation(user=user, opening_message=QUERY) if with_conversation else None
    events = list(ChatPipeline(verify_enabled=True).run(QUERY, owner=user, conversation=conversation))
    stages = {d.get("stage"): d for e, d in events if e == "verification"}
    return stages, events, conversation


@pytest.mark.django_db
def test_grounding_block_is_not_released_when_critic_passes(monkeypatch):
    stages, events, _conv = _run(monkeypatch, critic_passes=True)
    assert stages["critic_agent"]["passed"] is True            # the Critic genuinely passed
    answer = stages["answer"]
    assert answer["status"] == "BLOCK"                           # ...but grounding still blocks
    assert answer["passed"] is False
    statuses = [d.get("status") for e, d in events if e == "verification"]
    assert "PASS_WITH_DISCLOSURES" not in statuses and "PASS" not in statuses


@pytest.mark.django_db
def test_grounding_block_releases_no_answer(monkeypatch):
    _stages, events, conversation = _run(monkeypatch, critic_passes=True, with_conversation=True)
    done = [d for e, d in events if e == "done"]
    assert done and done[-1]["status"] == "failed_verification"
    assert done[-1]["verified"] is False
    assert any(e == "warning" and d.get("code") == "critic_blocked_deliverable" for e, d in events)
    assert not any(e == "deliverable" for e, _d in events)        # produced deliverables cleared
    # Only the blocked stub is persisted — never the unverified answer text.
    last = conversation.messages.filter(role="assistant").order_by("-seq").first()
    assert last is not None and last.content.startswith("[DELIVERABLE BLOCKED")


@pytest.mark.django_db
def test_failing_critic_also_blocks(monkeypatch):
    stages, _events, _conv = _run(monkeypatch, critic_passes=False)
    assert stages["answer"]["status"] == "BLOCK" and stages["answer"]["passed"] is False


@pytest.mark.parametrize("sentence", [
    "Allocate 2,00,000 to rent because competitors spend that much.",
    "Reserve 1,50,000 as a working-capital buffer for the first quarter.",
    "- The Hyderabad food delivery market grew 42% in 2024.",
    "Phase 1: capture 18% of local orders in 30 days.",
    "Launch with a budget of 5 lakh and reach breakeven in month 3.",
])
def test_budget_and_plan_sentences_are_not_exempt_from_grounding(sentence):
    from apps.guardrails.output import _NOT_A_CLAIM

    assert _NOT_A_CLAIM.match(sentence) is None, f"exempted from grounding: {sentence!r}"


# --------------------------------------------------------------------------- DEF-009-C: a blocked answer emits no answer text
# Advisor amendment A2 (2026-11-11), required before any streaming change (owner, master prompt Phase 2): a blocked run
# must send the browser nothing of the answer it blocked - no `token`, and no answer sentence inside any other event.
# The block is caused by a failing Critic; the answer check (`verify`) is the REAL one, so its own payload is tested too.

def _blocked_run_with_the_answer(monkeypatch):
    import apps.guardrails.critic as critic_mod
    from apps.billing.services import TokenService
    from apps.conversations.services import ensure_conversation
    from apps.llm.providers.fake import FakeProvider
    from apps.llm.router import ModelRouter
    from apps.pipeline.pipeline import ChatPipeline

    class Recording(ModelRouter):
        def __init__(self):
            super().__init__(providers={"fake": FakeProvider()})
            self.answer = ""

        def stream(self, messages, **kwargs):
            for chunk in super().stream(messages, **kwargs):
                self.answer += chunk
                yield chunk

    monkeypatch.setattr(critic_mod.CriticAgent, "evaluate", staticmethod(lambda *a, **k: _critic(False)))
    user = get_user_model().objects.create_user(email="def-009-c@example.com", password="x")
    TokenService.ensure_signup_grant(user)
    conversation = ensure_conversation(user=user, opening_message=QUERY)
    router = Recording()
    events = list(ChatPipeline(router=router, verify_enabled=True).run(QUERY, owner=user, conversation=conversation))
    return router.answer, events


def _sentences(text):
    import re

    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if len(s.strip()) >= 25]


@pytest.mark.django_db
def test_def_009_c_a_blocked_run_emits_no_token(monkeypatch):
    answer, events = _blocked_run_with_the_answer(monkeypatch)
    assert answer.strip(), "precondition: the model wrote an answer that was then blocked"
    assert [d for e, d in events if e == "done"][-1]["status"] == "failed_verification"   # precondition
    assert not [d for e, d in events if e == "token"], "a blocked run streamed answer text"


@pytest.mark.django_db
def test_def_009_c_no_event_carries_a_sentence_of_the_blocked_answer(monkeypatch):
    import json

    answer, events = _blocked_run_with_the_answer(monkeypatch)
    wire = json.dumps(events, default=str, ensure_ascii=False)
    leaked = [s for s in _sentences(answer) if s in wire]
    assert not leaked, f"the blocked answer reached the browser inside an event: {leaked[:3]}"


@pytest.mark.django_db
def test_def_009_c_an_unsourced_money_block_sends_no_money_sentence(monkeypatch):
    """A real unsourced-money block (the real `verify`): the money sentence reaches the browser nowhere - not in
    `unsourced_money`, not quoted in `notes` - and its count is still sent."""
    import json

    from apps.billing.services import TokenService
    from apps.conversations.models import Conversation
    from apps.llm.providers.fake import FakeProvider
    from apps.llm.router import ModelRouter
    from apps.pipeline.pipeline import ChatPipeline
    from apps.pipeline.tests.test_def_cc_041_lookup import _lease
    from rest_framework.test import APIClient

    money_sentence = "Your total monthly outlay is ₹25,000, payable on the 5th of every month."

    class FixedAnswer(ModelRouter):
        def __init__(self):
            super().__init__(providers={"fake": FakeProvider()})

        def stream(self, messages, **kwargs):
            yield money_sentence

    user = get_user_model().objects.create_user(email="def-009-c-money@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(user)
    client = APIClient()
    client.force_authenticate(user=user)
    conversation = Conversation.objects.create(user=user, title="DEF-009-C")
    events = list(ChatPipeline(router=FixedAnswer(), verify_enabled=True, agents_enabled=False).run(
        "What's my monthly rent?", owner=user, conversation=conversation, attachments=[_lease(client)]))
    done = [d for e, d in events if e == "done"][-1]
    assert done["status"] == "failed_verification", done                       # precondition: a money block
    warning = next(d for e, d in events if e == "warning" and d.get("code") == "critic_blocked_deliverable")
    assert "unsourced_money" in warning["reasons"]                              # precondition: the cause is money
    assert money_sentence not in json.dumps(events, default=str, ensure_ascii=False), "the blocked money sentence reached the browser"
    assert "25,000" not in json.dumps(events, default=str, ensure_ascii=False), "the blocked money figure reached the browser"
    answer_stage = next(d for e, d in events if e == "verification" and d.get("stage") == "answer")
    assert answer_stage["unsourced_money_count"] == 1 and answer_stage["unsourced_money"] == []


@pytest.mark.django_db
def test_def_009_c_a_delivered_answers_event_is_unchanged(monkeypatch):
    """Only a BLOCKED answer's event loses its text: a delivered answer is on screen anyway, and its event still
    carries the checker's unsupported sentences (which the DEF-CC-023/024 checks read)."""
    import apps.guardrails.critic as critic_mod
    import apps.guardrails.output as output_mod
    from apps.billing.services import TokenService
    from apps.pipeline.pipeline import ChatPipeline

    checked, real = [], output_mod.verify

    def spy(*a, **k):
        verdict = real(*a, **k)
        checked.append(verdict.as_dict())
        return verdict
    monkeypatch.setattr(output_mod, "verify", spy)
    monkeypatch.setattr(critic_mod.CriticAgent, "evaluate", staticmethod(lambda *a, **k: _critic(True)))
    user = get_user_model().objects.create_user(email="def-009-c-delivered@example.com", password="x")
    TokenService.ensure_signup_grant(user)
    events = list(ChatPipeline(verify_enabled=True).run(QUERY, owner=user))
    assert [d for e, d in events if e == "done"][-1]["status"] == "done"          # precondition: delivered
    stage = next(d for e, d in events if e == "verification" and d.get("stage") == "answer")
    assert checked[-1]["unsupported"], "precondition: the checker found unsupported sentences"
    assert stage["unsupported"] == checked[-1]["unsupported"]

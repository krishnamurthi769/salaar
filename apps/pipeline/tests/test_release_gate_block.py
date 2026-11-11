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

"""DEF-CC-032 + DEF-CC-030: a money block names the money, and does not claim a faithfulness failure that did not
happen. Fake verify/Critic only; no LLM."""
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model

QUERY = "What is the total monthly outlay in the attached lease?"


def _verdict(**extra):
    payload = {"status": "BLOCK", "passed": False, "faithfulness": 0.667, "checked": 9, "unsupported_count": 3,
               "unsupported": ["a", "b", "c"], "pii_leaks": [], "scope_ok": True,
               "unsourced_money": ["Total monthly outlay in Month 1: ₹20,500."], "faithfulness_blocked": False}
    payload.update(extra)
    return SimpleNamespace(passed=False, faithfulness=payload["faithfulness"], as_dict=lambda: dict(payload))


def _run(monkeypatch, verdict, tag):
    import apps.guardrails.critic as critic_mod
    import apps.guardrails.output as output_mod
    from apps.billing.services import TokenService
    from apps.conversations.services import ensure_conversation
    from apps.pipeline.pipeline import ChatPipeline
    monkeypatch.setattr(output_mod, "verify", lambda *a, **k: verdict)
    monkeypatch.setattr(critic_mod.CriticAgent, "evaluate", staticmethod(
        lambda *a, **k: SimpleNamespace(passed=True, verdict=SimpleNamespace(value="PASS"), findings=[],
                                        summary_rationale="test")))
    user = get_user_model().objects.create_user(email=f"def-cc-032-{tag}@example.com", password="x")
    TokenService.ensure_signup_grant(user)
    conversation = ensure_conversation(user=user, opening_message=QUERY)
    events = list(ChatPipeline(verify_enabled=True).run(QUERY, owner=user, conversation=conversation))
    warning = [d for e, d in events if e == "warning" and d.get("code") == "critic_blocked_deliverable"][-1]
    stored = conversation.messages.filter(role="assistant").order_by("-seq").first().content
    return warning, stored


@pytest.mark.django_db
def test_a_money_block_names_the_money_and_not_a_ratio_failure(monkeypatch):
    warning, stored = _run(monkeypatch, _verdict(), "money")
    assert warning["reasons"] == ["unsourced_money"]
    assert "1 money claim(s) appear in no source" in warning["message"]
    assert "checked claims are not supported" not in warning["message"]
    assert warning["message"] in stored and stored.startswith("[DELIVERABLE BLOCKED")


@pytest.mark.django_db
def test_both_causes_are_named_when_both_apply(monkeypatch):
    warning, _ = _run(monkeypatch, _verdict(faithfulness=0.1, faithfulness_blocked=True), "both")
    assert warning["reasons"] == ["unsourced_money", "unsupported_claims"]

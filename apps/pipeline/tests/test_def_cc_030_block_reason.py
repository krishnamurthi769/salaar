"""DEF-CC-030 (GATE_FIXES_SPEC.md Part 2; SIGN-10): when the release gate blocks, the warning and the stored message
state the real cause. Before the fix every block said "N critical invariant violation(s)" (N was 0 for unsupported
claims) and stored "violated SALAAR critical financial invariants", so every reloaded block looked financial.
Fake verify/Critic only; no LLM; no paid calls."""
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model

QUERY = ("Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget "
         "and give me a 90 day plan")


def _verdict(status="BLOCK", checked=3, unsupported=1, leaks=(), scope_ok=True):
    payload = {"status": status, "passed": status != "BLOCK", "faithfulness": 0.1, "checked": checked,
               "unsupported_count": unsupported, "unsupported": ["claim"] * unsupported,
               "pii_leaks": list(leaks), "scope_ok": scope_ok}
    return SimpleNamespace(passed=status != "BLOCK", faithfulness=0.1, as_dict=lambda: dict(payload))


def _critic(passed, findings=()):
    return SimpleNamespace(passed=passed, verdict=SimpleNamespace(value="PASS" if passed else "BLOCK"),
                           findings=list(findings), summary_rationale="test")


def _finding(dimension, severity="ERROR"):
    return SimpleNamespace(dimension=dimension, severity=severity, issue=f"{dimension}-check", detail="test")


def _run(monkeypatch, verdict, critic, tag):
    import apps.guardrails.critic as critic_mod
    import apps.guardrails.output as output_mod
    from apps.billing.services import TokenService
    from apps.conversations.services import ensure_conversation
    from apps.pipeline.pipeline import ChatPipeline
    monkeypatch.setattr(output_mod, "verify", lambda *a, **k: verdict)
    monkeypatch.setattr(critic_mod.CriticAgent, "evaluate", staticmethod(lambda *a, **k: critic))
    user = get_user_model().objects.create_user(email=f"def-cc-030-{tag}@example.com", password="x")
    TokenService.ensure_signup_grant(user)
    conversation = ensure_conversation(user=user, opening_message=QUERY)
    events = list(ChatPipeline(verify_enabled=True).run(QUERY, owner=user, conversation=conversation))
    warning = [d for e, d in events if e == "warning" and d.get("code") == "critic_blocked_deliverable"][-1]
    stored = conversation.messages.filter(role="assistant").order_by("-seq").first().content
    return warning, stored


@pytest.mark.django_db
def test_an_unsupported_claims_block_says_so_and_nothing_about_invariants(monkeypatch):
    warning, stored = _run(monkeypatch, _verdict(checked=3, unsupported=3), _critic(True), "faith")
    assert warning["reason"] == "unsupported_claims" and warning["reasons"] == ["unsupported_claims"]
    assert "3 of its 3 checked claims are not supported" in warning["message"]
    for text in (warning["message"], stored):
        assert "invariant" not in text.lower() and "financial" not in text.lower()
    assert stored.startswith("[DELIVERABLE BLOCKED") and warning["message"] in stored


@pytest.mark.django_db
def test_a_critic_financial_block_still_says_financial(monkeypatch):
    critic = _critic(False, [_finding("financial"), _finding("financial")])
    warning, stored = _run(monkeypatch, _verdict(status="PASS", unsupported=0), critic, "financial")
    assert warning["reason"] == "mathematical_contradiction"
    assert "2 financial check(s) failed" in warning["message"] and "financial" in stored


@pytest.mark.django_db
def test_a_non_financial_critic_block_names_the_critic(monkeypatch):
    critic = _critic(False, [_finding("geography"), _finding("business_model")])
    warning, _stored = _run(monkeypatch, _verdict(status="PASS", unsupported=0), critic, "critic")
    assert warning["reason"] == "invariant_violation"
    assert "2 of the Critic's checks failed" in warning["message"] and "financial" not in warning["message"]


@pytest.mark.django_db
def test_a_leak_block_names_the_leak_first(monkeypatch):
    warning, stored = _run(monkeypatch, _verdict(leaks=["email"]), _critic(True), "leak")
    assert warning["reasons"][0] == "data_leak" and "unsupported_claims" not in warning["reasons"]
    assert "must not leave the system" in stored


def test_the_restore_card_shows_the_recorded_cause_not_a_fixed_financial_label():
    """Static check of the reload path in chat.js (the browser check exercises it end to end)."""
    from pathlib import Path
    js = (Path(__file__).resolve().parents[3] / "frontend" / "assets" / "chat.js").read_text(encoding="utf-8")
    card = js[js.index('if (content.startsWith("[DELIVERABLE BLOCKED")) {'):][:1600]
    assert "escapeHtml(stated)" in card
    assert "internal mathematical contradictions were detected in the business model" not in card

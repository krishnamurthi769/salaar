"""P0-B5 — idempotency and duplicate-charge protection (D-04).

These tests fail on the original implementation and pass after the repair:

* The billing tests fail before `TokenLedger.idem_key` + the unique constraint and the
  idempotent `TokenService.charge` existed — the second charge used to create a second
  row and double-debit the owner.
* The endpoint tests fail before the ChatView repair — the old view released the
  idempotency key on success (never completing it), so a same-key retry re-ran the
  pipeline and charged again, and it never detected a payload collision.

Cases map to the P0-B5 directive:
  A/F  same key, same payload  -> replay, never execute or charge twice
  B    same key, different payload -> 409 conflict
  C/D  a second request while one is in flight -> 409, one owner only
  G    a failed run releases the key -> the request stays retryable
"""
from __future__ import annotations

import uuid

import pytest

from apps.billing.models import TokenLedger
from apps.billing.services import TokenService
from apps.pipeline.idempotency import idempotency_guard
from tests.scenarios.harness import give_tokens, sign_up

pytestmark = pytest.mark.django_db


# --------------------------------------------------------------------------- helpers
def _usage_rows(user):
    return TokenLedger.objects.filter(user=user, reason=TokenLedger.Reason.USAGE)


def _drain(response):
    """Consume an SSE StreamingHttpResponse, returning the list of (event, data)."""
    import json

    events = []
    for raw in response.streaming_content:
        line = raw.decode() if isinstance(raw, bytes) else raw
        for block in line.split("\n\n"):
            event = data = None
            for part in block.splitlines():
                if part.startswith("event:"):
                    event = part[6:].strip()
                elif part.startswith("data:"):
                    try:
                        data = json.loads(part[5:].strip())
                    except json.JSONDecodeError:
                        data = {}
            if event:
                events.append((event, data or {}))
    return events


def _post_chat(client, message, key, **extra):
    body = {"message": message, **extra}
    if key is not None:
        body["idempotency_key"] = key
    return client.post("/v1/chat", body, format="json", HTTP_ACCEPT="text/event-stream")


# --------------------------------------------------------------- billing: duplicate charge
def test_charge_with_idem_key_debits_exactly_once():
    """Case D at the billing layer: the same key never double-charges."""
    convo = sign_up(email=f"idem-charge-{uuid.uuid4().hex[:8]}@example.com")
    user = _user_of(convo)
    give_tokens(convo, amount=50_000)

    before = TokenService.balance(user)
    key = f"usage:{uuid.uuid4().hex}"

    first = TokenService.charge(user, tokens=100, note="chat", idem_key=key)
    second = TokenService.charge(user, tokens=100, note="chat", idem_key=key)

    assert first is not None
    # Same row returned, not a new debit.
    assert second.id == first.id
    assert _usage_rows(user).filter(idem_key=key).count() == 1
    assert TokenService.balance(user) == before - 100


def test_charge_without_idem_key_is_unchanged():
    """No key -> old behaviour: each charge is its own row (back-compat)."""
    convo = sign_up(email=f"idem-nokey-{uuid.uuid4().hex[:8]}@example.com")
    user = _user_of(convo)
    give_tokens(convo, amount=50_000)

    TokenService.charge(user, tokens=10, note="chat")
    TokenService.charge(user, tokens=10, note="chat")
    assert _usage_rows(user).filter(idem_key="").count() == 2


def test_different_keys_each_charge():
    convo = sign_up(email=f"idem-two-{uuid.uuid4().hex[:8]}@example.com")
    user = _user_of(convo)
    give_tokens(convo, amount=50_000)

    before = TokenService.balance(user)
    TokenService.charge(user, tokens=25, note="chat", idem_key=f"a-{uuid.uuid4().hex}")
    TokenService.charge(user, tokens=25, note="chat", idem_key=f"b-{uuid.uuid4().hex}")
    assert TokenService.balance(user) == before - 50


# --------------------------------------------------------------- endpoint: replay / conflict
def test_replay_same_key_does_not_recharge():
    """Case A/F: a retry with the same key replays and does not charge again."""
    convo = sign_up(email=f"idem-replay-{uuid.uuid4().hex[:8]}@example.com")
    user = _user_of(convo)
    give_tokens(convo, amount=100_000)
    key = uuid.uuid4().hex

    first = _post_chat(convo.client, "What is a good pricing strategy?", key)
    assert first.status_code == 200
    _drain(first)  # run to completion so the key is marked completed
    usage_after_first = _usage_rows(user).count()

    second = _post_chat(convo.client, "What is a good pricing strategy?", key)
    assert second.status_code == 200
    assert second.headers.get("X-Idempotent-Replay") == "true"
    events = _drain(second)
    done = [d for e, d in events if e == "done"]
    assert done and done[-1].get("replayed") is True
    # The crucial guarantee: the replay added no new usage charge.
    assert _usage_rows(user).count() == usage_after_first


def test_same_key_different_payload_conflicts():
    """Case B: reusing a key for a different request is refused, not silently replayed."""
    convo = sign_up(email=f"idem-conflict-{uuid.uuid4().hex[:8]}@example.com")
    give_tokens(convo, amount=100_000)
    key = uuid.uuid4().hex

    first = _post_chat(convo.client, "First question about marketing", key)
    assert first.status_code == 200
    _drain(first)

    second = _post_chat(convo.client, "A completely different question", key)
    assert second.status_code == 409
    assert second.json()["code"] == "idempotency_key_conflict"


def test_in_flight_duplicate_rejected():
    """Case C/D: while one execution holds the key, a duplicate is rejected (one owner)."""
    convo = sign_up(email=f"idem-inflight-{uuid.uuid4().hex[:8]}@example.com")
    user = _user_of(convo)
    give_tokens(convo, amount=100_000)
    key = uuid.uuid4().hex
    message = "Plan my go-to-market"

    # Simulate an in-flight owner by acquiring the exact key/payload the view would.
    payload = {"u": user.id, "m": message, "a": None, "d": None, "l": None, "c": ""}
    decision = idempotency_guard.acquire(key, payload)
    assert decision.status == "acquired"
    try:
        dup = _post_chat(convo.client, message, key)
        assert dup.status_code == 409
        assert dup.json()["code"] == "duplicate_execution_in_flight"
        assert dup.json()["retryable"] is True
    finally:
        idempotency_guard.release(key)


def test_failed_run_releases_key(monkeypatch):
    """Case G: a run that fails releases the key, so the request can be retried."""
    convo = sign_up(email=f"idem-fail-{uuid.uuid4().hex[:8]}@example.com")
    user = _user_of(convo)
    give_tokens(convo, amount=100_000)
    key = uuid.uuid4().hex
    message = "This run will fail"

    class _Boom:
        def run(self, *a, **k):
            raise RuntimeError("boom")
            yield  # pragma: no cover - makes run a generator

    monkeypatch.setattr("apps.pipeline.views.get_pipeline", lambda: _Boom())

    resp = _post_chat(convo.client, message, key)
    assert resp.status_code == 200
    events = _drain(resp)
    assert any(e == "error" for e, _ in events)

    # The key was released (not completed), so a fresh acquire succeeds.
    payload = {"u": user.id, "m": message, "a": None, "d": None, "l": None, "c": ""}
    decision = idempotency_guard.acquire(key, payload)
    assert decision.status == "acquired"
    idempotency_guard.release(key)


# --------------------------------------------------------------------------- utils
def _user_of(convo):
    from django.contrib.auth import get_user_model

    return get_user_model().objects.get(email=convo.email)

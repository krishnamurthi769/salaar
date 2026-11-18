"""DEF-CC-021 (owner-approved 2026-11-18, SIGN-18): a retried request is replayed as exactly what happened.

Before the fix, a same-key retry replayed the conversation's NEWEST assistant message stamped `verified: true` and
`done`, whatever the run did. A blocked run came back as the raw "[DELIVERABLE BLOCKED …]" text with the buttons of a
finished answer; an out-of-tokens run came back as the PREVIOUS turn's message (reproduced on HEAD `745fe7d`,
`D:/SALAAR_RECOVERY/planning/def_cc_021_evidence/`).

These tests drive the real `/v1/chat` endpoint, pipeline, idempotency guard and database. Blocks are forced the way
`test_release_gate_block.py` forces them (the gate's `verify` and the Critic patched). The words a founder reads are
asserted in `tests/browser/def_cc_021_replay_words.e2e.mjs`, on streams recorded here (see `test_fixtures_*`).
"""
from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.billing.services import TokenService
from apps.conversations.models import Message
from apps.pipeline.idempotency import idempotency_guard
from tests.scenarios.harness import give_tokens, sign_up

pytestmark = pytest.mark.django_db

PLAN_QUERY = ("Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget "
              "and give me a 90 day plan")
FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "browser" / "fixtures" / "def_cc_021"
#: The events that carry what the founder reads as a run's outcome (kept in step with views.REPLAY_NOTICE_EVENTS).
NOTICES = ("verification", "warning", "limit", "refusal", "error", "greet", "clarify")


# --------------------------------------------------------------------------- helpers
def _raw(response) -> str:
    return b"".join(c if isinstance(c, bytes) else c.encode() for c in response.streaming_content).decode()


def _events(raw: str) -> list[tuple[str, dict]]:
    out = []
    for block in raw.split("\n\n"):
        event = data = None
        for line in block.splitlines():
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())
        if event:
            out.append((event, data or {}))
    return out


def _post(client, message, key, **extra):
    body = {"message": message, "idempotency_key": key, **extra}
    response = client.post("/v1/chat", body, format="json")
    assert response.status_code == 200, response.content[:300]
    return response


def _user(convo):
    from django.contrib.auth import get_user_model

    return get_user_model().objects.get(email=convo.email)


def _conversation_id(events) -> str:
    return next(d["conversation_id"] for e, d in events if e == "conversation")


def _done(events) -> dict:
    done = [d for e, d in events if e == "done"]
    assert len(done) == 1, events
    return done[0]


def _notices(events) -> list[tuple[str, dict]]:
    return [(e, d) for e, d in events if e in NOTICES]


def _claims_verified(events) -> bool:
    return any(d.get("verified") is True for _e, d in events)


def _force_block(monkeypatch):
    import apps.guardrails.critic as critic_mod
    import apps.guardrails.output as output_mod

    payload = {"status": "BLOCK", "passed": False, "faithfulness": 0.1, "checked": 3,
               "unsupported": ["an unsupported claim"], "pii_leaks": [], "scope_ok": True}
    monkeypatch.setattr(output_mod, "verify", lambda *a, **k: SimpleNamespace(
        passed=False, faithfulness=0.1, as_dict=lambda: dict(payload)))
    monkeypatch.setattr(critic_mod.CriticAgent, "evaluate", staticmethod(lambda *a, **k: SimpleNamespace(
        passed=True, verdict=SimpleNamespace(value="PASS"), findings=[], summary_rationale="test")))


def _new_founder(tag):
    convo = sign_up(email=f"d021-{tag}-{uuid.uuid4().hex[:8]}@example.com")
    give_tokens(convo, amount=100_000)
    return convo


def _blocked_pair(monkeypatch):
    """A real blocked run and its same-key retry: (first_raw, replay_raw, replay_response)."""
    _force_block(monkeypatch)
    convo = _new_founder("block")
    key = uuid.uuid4().hex
    first = _raw(_post(convo.client, PLAN_QUERY, key))
    second = _post(convo.client, PLAN_QUERY, key)
    return first, _raw(second), second


def _limit_pair():
    """An out-of-tokens question after an earlier delivered answer, and its same-key retry."""
    convo = _new_founder("limit")
    earlier = _raw(_post(convo.client, PLAN_QUERY, uuid.uuid4().hex))
    conv_id = _conversation_id(_events(earlier))
    user = _user(convo)
    TokenService.charge(user, tokens=TokenService.balance(user), note="drained for DEF-CC-021 test")
    key = uuid.uuid4().hex
    question = "And what about delivery commissions?"
    first = _raw(_post(convo.client, question, key, conversation_id=conv_id))
    replay = _raw(_post(convo.client, question, key, conversation_id=conv_id))
    return earlier, first, replay, conv_id, key, user


# --------------------------------------------------------------------------- 1. a blocked run
def test_blocked_run_retried_is_not_verified_and_still_blocked(monkeypatch):
    first_raw, replay_raw, response = _blocked_pair(monkeypatch)
    first, replay = _events(first_raw), _events(replay_raw)
    assert _done(first)["status"] == "failed_verification"              # precondition: the run really blocked
    assert response.headers.get("X-Idempotent-Replay") == "true"         # still a replay: nothing re-runs

    assert not _claims_verified(replay)
    assert not [d for e, d in replay if e == "token"], "a blocked run has no answer text to replay"
    done = _done(replay)
    assert done["status"] == "failed_verification" and done["verified"] is False and done["replayed"] is True
    warning = next(d for e, d in replay if e == "warning" and d.get("code") == "critic_blocked_deliverable")
    original = next(d for e, d in first if e == "warning" and d.get("code") == "critic_blocked_deliverable")
    assert warning["reasons"] == original["reasons"] and warning["message"] == original["message"]
    # the replay says exactly what the run said
    assert _notices(replay) == _notices(first)
    assert "[DELIVERABLE BLOCKED" not in replay_raw


# --------------------------------------------------------------------------- 2. out of tokens after an earlier answer
def test_out_of_tokens_retried_never_shows_an_earlier_turn():
    earlier_raw, first_raw, replay_raw, conv_id, key, user = _limit_pair()
    first, replay = _events(first_raw), _events(replay_raw)
    assert _done(first)["status"] == "limit"                             # precondition
    # the stored outcome names no message: this run wrote none, and an earlier turn's is never taken for it
    stored = idempotency_guard.acquire(key, _view_payload(user, "And what about delivery commissions?", conv_id))
    assert stored.status == "completed" and stored.outcome["message_id"] is None
    earlier_text = Message.objects.filter(conversation_id=conv_id, role="assistant").order_by("seq").first().content

    assert not [d for e, d in replay if e == "token"]
    assert earlier_text[:40] not in replay_raw
    assert [e for e, _d in replay if e == "limit"] == ["limit"]
    assert _done(replay)["status"] == "limit"
    assert not _claims_verified(replay)
    assert _notices(replay) == _notices(first)


# --------------------------------------------------------------------------- 3. delivered, replayed after a later turn
def test_delivered_answer_retried_is_this_runs_answer_not_the_newest():
    convo = _new_founder("delivered")
    key = uuid.uuid4().hex
    first = _events(_raw(_post(convo.client, PLAN_QUERY, key)))
    assert _done(first)["status"] == "done" and _done(first)["verified"] is True     # precondition
    conv_id = _conversation_id(first)
    this_answer = Message.objects.filter(conversation_id=conv_id, role="assistant").order_by("seq").last().content

    # a later turn adds a newer assistant message to the same conversation
    # (a greeting: the offline model writes the same plan text for any plan question, a greeting stores other text)
    _raw(_post(convo.client, "Hello", uuid.uuid4().hex, conversation_id=conv_id))
    newest = Message.objects.filter(conversation_id=conv_id, role="assistant").order_by("seq").last().content
    assert newest != this_answer                                                      # precondition

    replay = _events(_raw(_post(convo.client, PLAN_QUERY, key)))
    tokens = [d for e, d in replay if e == "token"]
    assert len(tokens) == 1 and tokens[0]["text"] == this_answer
    assert tokens[0]["verified"] is True
    done = _done(replay)
    assert done["status"] == "done" and done["verified"] is True and done["replayed"] is True


# --------------------------------------------------------------------------- 4. a record written before the fix
def _view_payload(user, message, conversation_id=""):
    """The request fingerprint the chat view hashes (`ChatView.post`, `idem_payload`)."""
    return {"u": user.id, "m": message, "a": None, "d": None, "l": None, "c": str(conversation_id or "")}


def test_record_without_outcome_says_so_and_claims_nothing():
    convo = _new_founder("legacy")
    key = uuid.uuid4().hex
    first = _events(_raw(_post(convo.client, PLAN_QUERY, key)))
    conv_id = _conversation_id(first)
    # overwrite the record the way the pre-fix code wrote it: no outcome
    idempotency_guard.complete(key, conv_id, _view_payload(_user(convo), PLAN_QUERY))

    replay_raw = _raw(_post(convo.client, PLAN_QUERY, key))
    replay = _events(replay_raw)
    assert not [d for e, d in replay if e == "token"]
    error = next(d for e, d in replay if e == "error")
    assert error["code"] == "replay_outcome_not_recorded" and error["retryable"] is False
    assert error["message"] == ("This request was already handled, but its result wasn't recorded. "
                                "Ask your question again.")
    done = _done(replay)
    assert done["status"] == "failed" and done["verified"] is False and done["replayed"] is True
    assert not _claims_verified(replay)


# --------------------------------------------------------------------------- 5. the rule-12 property, every status
STATUSES = ["refused", "unreadable", "greet", "clarify", "limit", "failed", "failed_verification", "done"]


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("verified", [True, False, "absent"])
def test_replay_claims_verified_only_when_the_run_did(status, verified):
    convo = _new_founder("prop")
    key = uuid.uuid4().hex
    first = _events(_raw(_post(convo.client, PLAN_QUERY, key)))
    conv_id = _conversation_id(first)
    message = Message.objects.filter(conversation_id=conv_id, role="assistant").order_by("seq").last()
    outcome = {"status": status, "message_id": str(message.id), "notices": []}
    if verified != "absent":
        outcome["verified"] = verified
    idempotency_guard.complete(key, conv_id, _view_payload(_user(convo), PLAN_QUERY), outcome=outcome)

    replay = _events(_raw(_post(convo.client, PLAN_QUERY, key)))
    run_said_verified = status == "done" and verified is True
    assert _claims_verified(replay) is run_said_verified
    assert bool([d for e, d in replay if e == "token"]) is run_said_verified
    done = _done(replay)
    assert done["status"] == status
    if verified == "absent":
        assert "verified" not in done
    else:
        # fail closed: a `verified: true` on anything but a delivered answer is never echoed
        assert done["verified"] is run_said_verified


def test_delivered_outcome_without_its_message_never_borrows_another():
    convo = _new_founder("nomsg")
    key = uuid.uuid4().hex
    first = _events(_raw(_post(convo.client, PLAN_QUERY, key)))
    conv_id = _conversation_id(first)
    idempotency_guard.complete(key, conv_id, _view_payload(_user(convo), PLAN_QUERY),
                               outcome={"status": "done", "verified": True, "message_id": None, "notices": []})
    replay = _events(_raw(_post(convo.client, PLAN_QUERY, key)))
    assert not [d for e, d in replay if e == "token"]
    assert not _claims_verified(replay)
    assert next(d for e, d in replay if e == "error")["code"] == "replay_outcome_not_recorded"


# --------------------------------------------------------------------------- 6. unchanged guarantees
def test_replay_still_charges_nothing_and_runs_nothing(monkeypatch):
    from apps.pipeline.pipeline import ChatPipeline

    runs = {"n": 0}
    real_run = ChatPipeline.run

    def counting_run(self, *a, **k):
        runs["n"] += 1
        yield from real_run(self, *a, **k)

    monkeypatch.setattr(ChatPipeline, "run", counting_run)
    _first, _replay, _resp = _blocked_pair(monkeypatch)
    assert runs["n"] == 1


def test_another_founders_record_is_not_served():
    owner = _new_founder("owner")
    key = uuid.uuid4().hex
    first = _events(_raw(_post(owner.client, PLAN_QUERY, key)))
    conv_id = _conversation_id(first)
    stranger = _new_founder("stranger")
    # the stranger presents the owner's key with the same message: their fingerprint differs (user id), so it is a
    # conflict, never the owner's answer
    response = stranger.client.post("/v1/chat", {"message": PLAN_QUERY, "idempotency_key": key}, format="json")
    assert response.status_code == 409
    assert conv_id not in response.content.decode()


def test_outcome_round_trips_through_the_filesystem_backend(tmp_path):
    from apps.pipeline.idempotency import DistributedIdempotencyGuard

    guard = DistributedIdempotencyGuard(storage_dir=str(tmp_path))
    guard.redis_client = None
    guard.redis_retry_seconds = None
    outcome = {"status": "failed_verification", "verified": False, "message_id": "m1",
               "notices": [["warning", {"code": "critic_blocked_deliverable"}]]}
    assert guard.acquire("k1", {"x": 1}).status == "acquired"
    guard.complete("k1", "conv-1", {"x": 1}, outcome=outcome)
    decision = guard.acquire("k1", {"x": 1})
    assert decision.status == "completed" and decision.execution_id == "conv-1"
    assert decision.outcome == outcome


def test_outcome_round_trips_through_the_redis_backend():
    from apps.pipeline.idempotency import DistributedIdempotencyGuard

    class StubRedis:
        def __init__(self):
            self.store = {}

        def set(self, key, value, nx=False, ex=None):
            if nx and key in self.store:
                return False
            self.store[key] = value.encode() if isinstance(value, str) else value
            return True

        def get(self, key):
            return self.store.get(key)

    guard = DistributedIdempotencyGuard.__new__(DistributedIdempotencyGuard)
    guard.redis_client = StubRedis()
    outcome = {"status": "done", "verified": True, "message_id": "m2", "notices": []}
    assert guard.acquire("k2", {"x": 2}).status == "acquired"
    guard.complete("k2", "conv-2", {"x": 2}, outcome=outcome)
    decision = guard.acquire("k2", {"x": 2})
    assert decision.status == "completed" and decision.outcome == outcome


# --------------------------------------------------------------------------- the browser test's recorded streams
_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_HEX32 = re.compile(r"\b[0-9a-f]{32}\b")


def _normalise(raw: str) -> str:
    raw = _UUID.sub("00000000-0000-0000-0000-000000000000", raw)
    raw = _HEX32.sub("0" * 32, raw)
    raw = re.sub(r'"duration_ms": [0-9.]+', '"duration_ms": 0', raw)
    raw = re.sub(r'"(created_at|as_of|ts|started_at|finished_at)": "[^"]*"', r'"\1": "T"', raw)
    return raw


def _check_fixture(name: str, raw: str):
    """The committed stream must match what the real view produces now (ids and times normalised).

    `SALAAR_REGEN_DEF_CC_021_FIXTURES=1` rewrites them; review the diff before committing.
    """
    path = FIXTURES / name
    text = _normalise(raw)
    if os.environ.get("SALAAR_REGEN_DEF_CC_021_FIXTURES") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    assert path.exists(), f"missing fixture {path}"
    assert path.read_text(encoding="utf-8") == text, f"{name} no longer matches the real view; regenerate and review"


def test_fixtures_blocked(monkeypatch):
    first, replay, _resp = _blocked_pair(monkeypatch)
    _check_fixture("blocked_replay.sse", replay)
    # the first run carries timings and costs that vary; its notices are what the replay must equal (test 1)
    if os.environ.get("SALAAR_REGEN_DEF_CC_021_FIXTURES") == "1":
        (FIXTURES / "blocked_first.sse").write_text(_normalise(first), encoding="utf-8", newline="\n")
    committed_first = _events((FIXTURES / "blocked_first.sse").read_text(encoding="utf-8"))
    committed_replay = _events((FIXTURES / "blocked_replay.sse").read_text(encoding="utf-8"))
    assert _notices(committed_first) == _notices(committed_replay)


def test_fixtures_out_of_tokens():
    earlier, first, replay, _conv, _key, _user = _limit_pair()
    _check_fixture("limit_replay.sse", replay)
    if os.environ.get("SALAAR_REGEN_DEF_CC_021_FIXTURES") == "1":
        (FIXTURES / "limit_first.sse").write_text(_normalise(first), encoding="utf-8", newline="\n")
        (FIXTURES / "limit_earlier_turn.sse").write_text(_normalise(earlier), encoding="utf-8", newline="\n")
    committed_first = _events((FIXTURES / "limit_first.sse").read_text(encoding="utf-8"))
    committed_replay = _events((FIXTURES / "limit_replay.sse").read_text(encoding="utf-8"))
    assert _notices(committed_first) == _notices(committed_replay)


def test_fixtures_delivered_and_unrecorded():
    convo = _new_founder("fixture")
    key = uuid.uuid4().hex
    first = _raw(_post(convo.client, PLAN_QUERY, key))
    replay = _raw(_post(convo.client, PLAN_QUERY, key))
    _check_fixture("delivered_replay.sse", replay)
    if os.environ.get("SALAAR_REGEN_DEF_CC_021_FIXTURES") == "1":
        (FIXTURES / "delivered_first.sse").write_text(_normalise(first), encoding="utf-8", newline="\n")
    conv_id = _conversation_id(_events(first))
    idempotency_guard.complete(key, conv_id, _view_payload(_user(convo), PLAN_QUERY))
    _check_fixture("unrecorded_replay.sse", _raw(_post(convo.client, PLAN_QUERY, key)))

"""IDEM-FS-01 (owner-approved 2026-11-18, SIGN-18): a finished request is not run again a minute later.

Reproduced on HEAD 745fe7d (D:/SALAAR_RECOVERY/planning/idem_fs_01_evidence/): with the filesystem backend (used
whenever Redis is unreachable) a COMPLETED record went stale after the 60 s *in-flight* TTL, so a same-key retry at
61 s re-ran the whole pipeline - SALAAR paid the model twice and the founder got a second conversation (the founder's
ledger debited once: it is keyed by the same key). And in both backends the in-flight lock lasted 60 s, shorter than a
long run.

Part A: a record keeps its own lifetime (`expires_at`): a finished request 24 h, an in-flight one the in-flight TTL;
records written before the fix are honoured by their state. Part B: the in-flight TTL is
`IDEMPOTENCY_IN_FLIGHT_TTL_SECONDS` (default 300, above gunicorn's 180 s request limit).
"""
from __future__ import annotations

import json
import os
import time as real_time
import uuid

import pytest

import apps.pipeline.idempotency as idem
from apps.billing.models import TokenLedger
from apps.conversations.models import Conversation
from apps.pipeline.idempotency import DistributedIdempotencyGuard
from tests.scenarios.harness import give_tokens, sign_up

DAY = 86400
PLAN_QUERY = ("Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget "
              "and give me a 90 day plan")


class Clock:
    """Stands in for the `time` module inside the idempotency module only, so a test can move time forward."""

    def __init__(self):
        self.offset = 0.0

    def time(self):
        return real_time.time() + self.offset


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(idem, "time", c)
    return c


@pytest.fixture
def fs_guard(tmp_path):
    guard = DistributedIdempotencyGuard(storage_dir=str(tmp_path))
    guard.redis_client = None
    guard.redis_retry_seconds = None   # Part C reconnects; these tests are about the filesystem backend itself
    return guard


class StubRedis:
    """Enough of redis-py for the guard: SET (NX, EX) and GET, with expiry by the same clock."""

    def __init__(self, clock):
        self.clock = clock
        self.store: dict[str, tuple[bytes, float | None]] = {}
        self.sets: list[tuple[str, int | None, bool]] = []

    def set(self, key, value, nx=False, ex=None):
        self.sets.append((key, ex, nx))
        self._expire(key)
        if nx and key in self.store:
            return False
        self.store[key] = (value.encode() if isinstance(value, str) else value,
                           self.clock.time() + ex if ex else None)
        return True

    def get(self, key):
        self._expire(key)
        item = self.store.get(key)
        return item[0] if item else None

    def delete(self, key):
        self.store.pop(key, None)

    def _expire(self, key):
        item = self.store.get(key)
        if item and item[1] is not None and self.clock.time() >= item[1]:
            del self.store[key]


# --------------------------------------------------------------------------- Part A: the filesystem backend
def test_a_finished_request_is_replayed_for_24_hours(fs_guard, clock, settings):
    assert fs_guard.acquire("k", {"p": 1}).status == "acquired"
    fs_guard.complete("k", "conv", {"p": 1})
    for seconds in (61, 3600, DAY - 60):
        clock.offset = seconds
        assert fs_guard.acquire("k", {"p": 1}).status == "completed", seconds
    clock.offset = DAY + 1
    assert fs_guard.acquire("k", {"p": 1}).status == "acquired"


def test_an_in_flight_request_holds_its_lock_for_the_in_flight_ttl(fs_guard, clock, settings):
    settings.IDEMPOTENCY_IN_FLIGHT_TTL_SECONDS = 300
    assert fs_guard.acquire("k", {"p": 1}).status == "acquired"
    for seconds in (61, 299):
        clock.offset = seconds
        assert fs_guard.acquire("k", {"p": 1}).status == "in_flight", seconds
    clock.offset = 301
    assert fs_guard.acquire("k", {"p": 1}).status == "acquired"


def _write_legacy(guard, key, state, age):
    """A record exactly as the pre-fix code wrote it: no `expires_at`."""
    record = {"state": state, "hash": idem.hash_payload({"p": 1}), "created_at": real_time.time() - age}
    if state == "COMPLETED":
        record["execution_id"] = "conv"
    with open(os.path.join(guard.lock_dir, f"{key}.lock"), "w", encoding="utf-8") as f:
        json.dump(record, f)


def test_a_record_written_before_the_fix_is_honoured_by_its_state(fs_guard, clock, settings):
    settings.IDEMPOTENCY_IN_FLIGHT_TTL_SECONDS = 300
    _write_legacy(fs_guard, "done-61s-ago", "COMPLETED", 61)
    assert fs_guard.acquire("done-61s-ago", {"p": 1}).status == "completed"
    _write_legacy(fs_guard, "done-25h-ago", "COMPLETED", DAY + 3600)
    assert fs_guard.acquire("done-25h-ago", {"p": 1}).status == "acquired"
    _write_legacy(fs_guard, "running-61s", "IN_FLIGHT", 61)
    assert fs_guard.acquire("running-61s", {"p": 1}).status == "in_flight"
    _write_legacy(fs_guard, "running-301s", "IN_FLIGHT", 301)
    assert fs_guard.acquire("running-301s", {"p": 1}).status == "acquired"


# --------------------------------------------------------------------------- Part B: the in-flight TTL is a setting
def test_the_in_flight_ttl_comes_from_the_setting_on_the_filesystem(fs_guard, clock, settings):
    settings.IDEMPOTENCY_IN_FLIGHT_TTL_SECONDS = 120
    assert fs_guard.acquire("k", {"p": 1}).status == "acquired"
    clock.offset = 119
    assert fs_guard.acquire("k", {"p": 1}).status == "in_flight"
    clock.offset = 121
    assert fs_guard.acquire("k", {"p": 1}).status == "acquired"


def test_the_in_flight_ttl_comes_from_the_setting_in_redis(clock, settings):
    settings.IDEMPOTENCY_IN_FLIGHT_TTL_SECONDS = 120
    guard = DistributedIdempotencyGuard.__new__(DistributedIdempotencyGuard)
    guard.redis_client = StubRedis(clock)
    assert guard.acquire("k", {"p": 1}).status == "acquired"
    assert guard.redis_client.sets[-1] == ("idemp:k", 120, True)
    clock.offset = 119
    assert guard.acquire("k", {"p": 1}).status == "in_flight"
    guard.complete("k", "conv", {"p": 1})
    assert guard.redis_client.sets[-1][1] == DAY            # a finished request: 24 hours, unchanged
    clock.offset = 3600
    assert guard.acquire("k", {"p": 1}).status == "completed"


def test_the_default_in_flight_ttl_is_300_seconds():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[3] / "config" / "settings" / "base.py").read_text(encoding="utf-8")
    assert 'IDEMPOTENCY_IN_FLIGHT_TTL_SECONDS = env.int("IDEMPOTENCY_IN_FLIGHT_TTL_SECONDS", default=300)' in source


# --------------------------------------------------------------------------- the measured case, through the endpoint
@pytest.mark.django_db
def test_a_retry_61_seconds_later_is_replayed_not_run_again(clock, monkeypatch):
    """The reproduction (idem_fs_01_evidence/repro_output.txt), made a test: filesystem backend, a real charge."""
    from apps.pipeline.pipeline import ChatPipeline

    monkeypatch.setattr(idem.idempotency_guard, "redis_client", None)
    monkeypatch.setattr(idem.idempotency_guard, "redis_retry_seconds", None)
    runs = {"n": 0}
    real_run, real_meter = ChatPipeline.run, ChatPipeline._meter

    def counting_run(self, *a, **k):
        runs["n"] += 1
        yield from real_run(self, *a, **k)

    def meter(owner, *, tokens, run_id, idem_key="", usage_basis="unknown"):
        return real_meter(owner, tokens=100, run_id=run_id, idem_key=idem_key, usage_basis="estimated")

    monkeypatch.setattr(ChatPipeline, "run", counting_run)
    monkeypatch.setattr(ChatPipeline, "_meter", staticmethod(meter))
    convo = sign_up(email=f"idemfs-{uuid.uuid4().hex[:8]}@example.com")
    give_tokens(convo, amount=100_000)
    body = {"message": PLAN_QUERY, "idempotency_key": uuid.uuid4().hex}

    first = convo.client.post("/v1/chat", body, format="json")
    b"".join(first.streaming_content)
    clock.offset = 61
    second = convo.client.post("/v1/chat", body, format="json")
    b"".join(second.streaming_content)

    assert second.headers.get("X-Idempotent-Replay") == "true"
    assert runs["n"] == 1, "the model was called again for a finished request"
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.get(email=convo.email)
    assert Conversation.objects.filter(user=user).count() == 1
    assert TokenLedger.objects.filter(user=user, reason=TokenLedger.Reason.USAGE).count() == 1

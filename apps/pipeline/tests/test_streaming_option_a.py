"""Command Centre item 4, option A (owner-approved 2026-11-19: SIGN-24, SIGN-25, billing SIGN-27).

While the answer is written the founder sees honest progress - a word count, never a word of the answer - then the
real number of claims checked, then the whole verified answer at once. Stop really stops: the model's stream is
closed, the tokens it had used are charged as an estimate (choice (i)), and the conversation says "Stopped by you".
Timings are recorded on every answer. Offline: a slow fake provider, nothing paid.
"""
from __future__ import annotations

import json
import time
import uuid

import pytest
from django.contrib.auth import get_user_model

from apps.billing.models import TokenLedger
from apps.billing.services import TokenService
from apps.conversations.models import Conversation, Message
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline.pipeline import ChatPipeline

pytestmark = pytest.mark.django_db

QUESTION = ("Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget "
            "and give me a 90 day plan")
WORDS = ("Check the lock-in period, the notice period, the escalation clause, who pays maintenance, and whether the "
         "deposit is refundable. Ask for every promise in writing before you sign anything at all.").split(" ")


class SlowProvider(FakeProvider):
    """Writes one word every `delay` seconds and records how far it got and whether it was closed early.
    Named "sarvam" so its usage is billable, as a real model's is. It keeps a reference to every stream it opens, as
    a real client's connection pool can, so a stream is closed only when SALAAR closes it - not by Python tidying up
    an object nobody refers to any more."""

    name = "sarvam"

    def __init__(self, delay=0.04):
        super().__init__()
        self.delay = delay
        self.sent = 0
        self.closed_early = False
        self.open_streams = []

    def stream(self, messages, **kwargs):
        stream = self._words()
        self.open_streams.append(stream)
        return stream

    def _words(self):
        try:
            for i, word in enumerate(WORDS):
                time.sleep(self.delay)
                self.sent += 1
                yield word if i == 0 else " " + word
        except GeneratorExit:
            self.closed_early = True
            raise


@pytest.fixture
def user(db):
    u = get_user_model().objects.create_user(email="option-a@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(u)
    return u


def _pipeline(provider):
    return ChatPipeline(router=ModelRouter(providers={"fake": provider}), verify_enabled=True, agents_enabled=False)


def _run(user, provider, settings):
    settings.CHAT_PROGRESS_INTERVAL_SECONDS = 0.1
    conversation = Conversation.objects.create(user=user, title="option A")
    events = list(_pipeline(provider).run(QUESTION, owner=user, conversation=conversation))
    return events, conversation


def _progress(events):
    return [d for e, d in events if e == "lifecycle" and d.get("step") == "writing"]


# --------------------------------------------------------------------------- progress, never text
def test_progress_counts_words_while_writing_and_never_shows_one(user, settings):
    events, _conv = _run(user, SlowProvider(), settings)
    progress = _progress(events)
    assert len(progress) >= 3, "no honest progress while the answer was written"
    counts = [d["words"] for d in progress]
    assert counts == sorted(counts) and counts[-1] > counts[0], counts
    # The exact fixed template, with only a number filled in: no word of the answer can be in it.
    assert all(d["message"] == f"Writing your answer — about {d['words']} words so far." for d in progress)
    assert all(set(d) <= {"stage", "status", "step", "words", "message", "execution_id"} for d in progress)


def test_nothing_sent_while_writing_carries_answer_text(user, settings):
    """Everything sent before the check starts (all progress included) carries no word of the answer. A passed
    answer's own check result, sent once checking ends, may: that answer is released whole a moment later."""
    events, _conv = _run(user, SlowProvider(), settings)
    checking = next(i for i, (e, d) in enumerate(events) if e == "lifecycle" and d.get("step") == "checking")
    before = json.dumps(events[:checking], ensure_ascii=False)
    assert "lock-in period" not in before and "escalation clause" not in before


# --------------------------------------------------------------------------- the checks, then one release
def test_the_check_is_announced_with_the_real_claim_count(user, settings):
    events, _conv = _run(user, SlowProvider(), settings)
    names = [(e, d.get("step")) for e, d in events]
    checking = names.index(("lifecycle", "checking"))
    checked = next(d for e, d in events if e == "lifecycle" and d.get("step") == "checked")
    stage = next(d for e, d in events if e == "verification" and d.get("stage") == "answer")
    assert checking < names.index(("verification", None))
    assert checked["claims"] == stage["checked"]
    assert checked["message"] == f"Checked {stage['checked']} claims against your sources."


def test_a_passed_answer_is_released_whole_in_one_event(user, settings):
    events, conversation = _run(user, SlowProvider(), settings)
    tokens = [d for e, d in events if e == "token"]
    assert len(tokens) == 1
    stored = Message.objects.filter(conversation=conversation, role="assistant").order_by("seq").last().content
    assert tokens[0]["text"] == stored == "".join(w if i == 0 else " " + w for i, w in enumerate(WORDS))


# --------------------------------------------------------------------------- timings
def test_every_answer_records_its_timings(user, settings):
    events, _conv = _run(user, SlowProvider(delay=0.02), settings)
    timing = [d for e, d in events if e == "done"][-1]["timing"]
    for key in ("first_progress_ms", "generation_ms", "checking_ms", "total_ms"):
        assert isinstance(timing[key], (int, float)) and timing[key] >= 0, (key, timing)
    assert timing["generation_ms"] >= 0.02 * len(WORDS) * 1000 * 0.8          # the provider's real pace
    assert timing["total_ms"] >= timing["generation_ms"]


# --------------------------------------------------------------------------- Stop really stops; choice (i)
def _stop_after_progress(user, settings, n=2):
    settings.CHAT_PROGRESS_INTERVAL_SECONDS = 0.1
    provider = SlowProvider()
    conversation = Conversation.objects.create(user=user, title="stopped")
    run = _pipeline(provider).run(QUESTION, owner=user, conversation=conversation)
    seen = []
    for event, data in run:
        seen.append((event, data))
        if len(_progress(seen)) >= n:
            run.close()          # what the server does when the founder's browser has gone
            break
    return provider, conversation, seen


def test_stop_closes_the_models_stream_early(user, settings):
    provider, _conv, seen = _stop_after_progress(user, settings)
    assert provider.closed_early, "the model kept writing after the founder stopped"
    assert provider.sent < len(WORDS)
    assert not [e for e, _d in seen if e in ("verification", "token")]


def test_stop_stores_stopped_by_you(user, settings):
    _provider, conversation, _seen = _stop_after_progress(user, settings)
    last = Message.objects.filter(conversation=conversation, role="assistant").order_by("seq").last()
    assert last is not None and last.content.startswith("[GENERATION INTERRUPTED") and last.content.endswith(
        "Stopped by you.")


def test_stop_charges_the_tokens_used_as_an_estimate(user, settings):
    """Choice (i), SIGN-27: the founder is charged for what the model wrote before Stop, estimated, once."""
    provider, _conv, _seen = _stop_after_progress(user, settings)
    rows = TokenLedger.objects.filter(user=user, reason=TokenLedger.Reason.USAGE)
    assert rows.count() == 1
    row = rows.get()
    assert row.usage_basis == "estimated" and row.delta < 0
    full = _run(user, SlowProvider(), settings)    # the same question answered in full, for comparison
    full_rows = TokenLedger.objects.filter(user=user, reason=TokenLedger.Reason.USAGE).order_by("seq")
    assert -row.delta < -full_rows.last().delta, "a stopped answer was charged as much as a full one"


def test_the_router_records_a_stopped_stream_as_estimated(settings):
    provider = SlowProvider(delay=0)
    router = ModelRouter(providers={"fake": provider})
    stream = router.stream([], tier="strong")
    for _ in range(3):
        next(stream)
    stream.close()
    assert provider.closed_early
    calls = router.usage.calls
    assert len(calls) == 1 and calls[0].basis == "estimated" and calls[0].kind == "stream"
    assert calls[0].output_tokens > 0


def test_a_failed_stream_is_still_never_charged():
    """Only a stream the founder stopped is recorded early; a provider failure is not (DEF-CC-018, unchanged)."""
    from apps.llm.errors import LLMError

    class Failing(SlowProvider):
        def stream(self, messages, **kwargs):
            yield "Partial"
            raise LLMError("provider down")

    router = ModelRouter(providers={"fake": Failing(delay=0)})
    with pytest.raises(LLMError):
        list(router.stream([], tier="strong"))
    assert router.usage.calls == []


# --------------------------------------------------------------------------- Stop through the real chat endpoint
def _post(client, key):
    return client.post("/v1/chat", {"message": QUESTION, "idempotency_key": key}, format="json",
                       HTTP_ACCEPT="text/event-stream")


def test_stop_through_the_chat_endpoint_stops_the_model_and_charges_each_run_once(monkeypatch, settings):
    """The whole path: the founder's browser goes, the server closes the response (what gunicorn does when a write
    fails), the view's stream ends, and with it the answer's run and the model's stream. The stopped part is charged under its own key, so the
    same key retried runs again in full and is charged for that too (choice (i): every run pays for what it used)."""
    from tests.scenarios.harness import give_tokens, sign_up

    settings.CHAT_PROGRESS_INTERVAL_SECONDS = 0.1
    convo = sign_up(email=f"option-a-{uuid.uuid4().hex[:6]}@example.com")
    give_tokens(convo, amount=50_000)
    user = get_user_model().objects.get(email=convo.email)
    provider = SlowProvider()
    monkeypatch.setattr("apps.pipeline.views.get_pipeline", lambda: ChatPipeline(
        router=ModelRouter(providers={"fake": provider}), verify_enabled=True, agents_enabled=False))
    key = uuid.uuid4().hex

    response = _post(convo.client, key)
    assert response.status_code == 200
    seen = b""
    for chunk in response.streaming_content:
        seen += chunk if isinstance(chunk, bytes) else chunk.encode()
        if seen.count(b'"step": "writing"') >= 2:
            break
    response.close()
    assert provider.closed_early, "the model kept writing after the founder's browser had gone"
    assert provider.sent < len(WORDS)
    assert b"lock-in period" not in seen and b"event: token" not in seen
    rows = TokenLedger.objects.filter(user=user, reason=TokenLedger.Reason.USAGE)
    assert [(r.idem_key, r.usage_basis) for r in rows] == [(f"usage:{key}:stopped", "estimated")]

    again = _post(convo.client, key)
    assert again.status_code == 200
    body = b"".join(c if isinstance(c, bytes) else c.encode() for c in again.streaming_content)
    assert b"event: token" in body, "the same key, retried after Stop, did not run again"
    rows = TokenLedger.objects.filter(user=user, reason=TokenLedger.Reason.USAGE).order_by("seq")
    assert [r.idem_key for r in rows] == [f"usage:{key}:stopped", f"usage:{key}"]
    assert -rows.last().delta > -rows.first().delta


class HeldPipeline(ChatPipeline):
    """Keeps every run it starts, as a log handler or a debugger could, so a run is closed only when the chat view
    closes it - not by Python tidying up an object nobody refers to any more."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.runs = []

    def run(self, *args, **kwargs):
        run = super().run(*args, **kwargs)
        self.runs.append(run)
        return run


def test_the_chat_view_itself_closes_a_stopped_run(monkeypatch, settings):
    """STOP-VIEW-01 (SIGN-28): when the founder's browser goes, the chat view closes the answer's run explicitly, so
    the model stops even if something else still holds the run."""
    from tests.scenarios.harness import give_tokens, sign_up

    settings.CHAT_PROGRESS_INTERVAL_SECONDS = 0.1
    convo = sign_up(email=f"stop-view-{uuid.uuid4().hex[:6]}@example.com")
    give_tokens(convo, amount=50_000)
    provider = SlowProvider()
    pipeline = HeldPipeline(router=ModelRouter(providers={"fake": provider}), verify_enabled=True,
                            agents_enabled=False)
    monkeypatch.setattr("apps.pipeline.views.get_pipeline", lambda: pipeline)

    response = _post(convo.client, uuid.uuid4().hex)
    seen = b""
    for chunk in response.streaming_content:
        seen += chunk if isinstance(chunk, bytes) else chunk.encode()
        if seen.count(b'"step": "writing"') >= 2:
            break
    response.close()
    assert len(pipeline.runs) == 1
    assert provider.closed_early, "the model kept writing: the view did not close the run"
    assert provider.sent < len(WORDS)


class FailsToClose:
    """A run whose own clean-up fails when it is closed (say, the database is gone as it stores "Stopped by you")."""

    def run(self, *args, **kwargs):
        try:
            for words in (5, 10, 15, 20, 25, 30):
                time.sleep(0.05)
                yield ("lifecycle", {"stage": "GENERATION", "status": "running", "step": "writing", "words": words,
                                     "message": f"Writing your answer — about {words} words so far."})
        except GeneratorExit:
            raise RuntimeError("could not store the stopped answer")


def test_a_run_that_fails_to_close_still_frees_its_key(monkeypatch):
    """STOP-VIEW-01: closing the run happens before the key is released; if closing fails, the key is still
    released, so the founder's retry runs instead of being refused as already in progress."""
    from tests.scenarios.harness import give_tokens, sign_up

    convo = sign_up(email=f"stop-fail-{uuid.uuid4().hex[:6]}@example.com")
    give_tokens(convo, amount=50_000)
    monkeypatch.setattr("apps.pipeline.views.get_pipeline", lambda: FailsToClose())
    key = uuid.uuid4().hex

    response = _post(convo.client, key)
    for chunk in response.streaming_content:
        if b'"step": "writing"' in (chunk if isinstance(chunk, bytes) else chunk.encode()):
            break
    response.close()
    again = _post(convo.client, key)
    assert again.status_code == 200, again.status_code

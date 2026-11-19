"""Command Centre item 5 (owner-approved 2026-11-19, SIGN-29): edit a question, regenerate an answer.

Regenerate answers the latest question again in place: no second copy of the question, the old answer replaced.
Edit replaces a question and everything after it. Replaced messages are kept, marked replaced, and hidden from every
reader: the model's history, the reload, the list's count, export, the share link and a same-key replay.
Offline: a recording fake model named "sarvam" (so its usage is billable, as a real model's is). Nothing paid.
"""
from __future__ import annotations

import json
import uuid

import pytest
from django.contrib.auth import get_user_model

from apps.billing.models import TokenLedger
from apps.conversations.models import Message
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline.pipeline import ChatPipeline

pytestmark = pytest.mark.django_db

Q1 = "Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget and give me a 90 day plan"
Q2 = "Analyse the market for a cloud kitchen in Bengaluru with a 3 lakh budget and give me a 60 day plan"
Q1_EDITED = "Analyse the market for a food delivery startup in Pune with a 5 lakh budget and give me a 90 day plan"


class RecordingModel(FakeProvider):
    """Answers "Answer 1", "Answer 2", ... and keeps every message list it was sent."""

    name = "sarvam"

    def __init__(self):
        super().__init__()
        self.inputs: list[list[dict]] = []

    def stream(self, messages, **kwargs):
        self.inputs.append([{"role": getattr(m, "role", None) or m["role"],
                             "content": getattr(m, "content", None) or m["content"]} for m in messages])
        yield f"Answer {len(self.inputs)}: start with one zone and interview ten customers this week."


@pytest.fixture
def setup(monkeypatch):
    from tests.scenarios.harness import give_tokens, sign_up

    convo = sign_up(email=f"item5-{uuid.uuid4().hex[:6]}@example.com")
    give_tokens(convo, amount=200_000)
    model = RecordingModel()
    monkeypatch.setattr("apps.pipeline.views.get_pipeline", lambda: ChatPipeline(
        router=ModelRouter(providers={"fake": model}), agents_enabled=False))
    return convo, model


def _events(response) -> list[tuple[str, dict]]:
    body = b"".join(c if isinstance(c, bytes) else c.encode() for c in response.streaming_content).decode()
    out = []
    for block in body.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in lines:
            out.append((lines["event"], json.loads(lines.get("data", "{}"))))
    return out


def _ask(client, message, conversation_id=None, **extra):
    body = {"message": message, "idempotency_key": uuid.uuid4().hex, **extra}
    if conversation_id:
        body["conversation_id"] = str(conversation_id)
    response = client.post("/v1/chat", body, format="json", HTTP_ACCEPT="text/event-stream")
    if response.status_code != 200:
        return response, []
    events = _events(response)
    return response, events


def _conversation_id(events):
    return next(d["conversation_id"] for e, d in events if e == "conversation")


def _live(conversation_id):
    return list(Message.objects.filter(conversation_id=conversation_id, replaced_at__isnull=True).order_by("seq"))


def _user_contents(model_input):
    return [m["content"] for m in model_input if m["role"] == "user"]


# --------------------------------------------------------------------------- regenerate
def test_regenerate_answers_the_same_question_again_in_place(setup):
    convo, model = setup
    _r, first = _ask(convo.client, Q1)
    conv = _conversation_id(first)
    question = Message.objects.get(conversation_id=conv, role="user")
    old_answer = Message.objects.get(conversation_id=conv, role="assistant")

    _r, events = _ask(convo.client, Q1, conv, regenerate_question=str(question.id))
    assert any(e == "token" for e, _d in events), events

    live = _live(conv)
    assert [(m.role, m.pk == question.pk) for m in live] == [("user", True), ("assistant", False)]
    assert live[1].content.startswith("Answer 2")
    assert Message.objects.filter(conversation_id=conv, role="user").count() == 1, "the question was stored twice"
    old_answer.refresh_from_db()
    assert old_answer.replaced_at is not None, "the old answer must be kept, marked replaced"

    # What the model was sent for the regenerated answer: the question once, and no replaced answer.
    sent = model.inputs[-1]
    assert _user_contents(sent).count(Q1) == 1, _user_contents(sent)
    assert not any("Answer 1" in m["content"] for m in sent)


def test_regenerate_only_the_latest_question(setup):
    convo, _model = setup
    _r, first = _ask(convo.client, Q1)
    conv = _conversation_id(first)
    _ask(convo.client, Q2, conv)
    older = Message.objects.get(conversation_id=conv, role="user", content=Q1)
    response, _e = _ask(convo.client, Q1, conv, regenerate_question=str(older.id))
    assert response.status_code == 409
    assert response.json()["message"] == "This conversation changed in another tab. Reload to see the latest."
    assert len(_live(conv)) == 4


# --------------------------------------------------------------------------- edit
def test_edit_replaces_the_question_and_everything_after_it(setup):
    convo, model = setup
    _r, first = _ask(convo.client, Q1)
    conv = _conversation_id(first)
    _ask(convo.client, Q2, conv)
    original = Message.objects.get(conversation_id=conv, role="user", content=Q1)

    _r, events = _ask(convo.client, Q1_EDITED, conv, edit_of=str(original.id))
    assert any(e == "token" for e, _d in events), events

    live = _live(conv)
    assert [(m.role, m.content[:9]) for m in live] == [("user", Q1_EDITED[:9]), ("assistant", "Answer 3:")]
    assert live[0].content == Q1_EDITED and live[0].replaces_id == original.pk
    assert Message.objects.filter(conversation_id=conv, replaced_at__isnull=False).count() == 4   # Q1, A1, Q2, A2

    sent = model.inputs[-1]
    joined = " ".join(m["content"] for m in sent)
    assert Q1_EDITED in joined and Q1 not in joined and Q2 not in joined and "Answer 1" not in joined


def test_a_refused_edit_replaces_nothing(setup):
    """The safety screen refuses before anything is stored, so the conversation is not wiped for nothing."""
    convo, _model = setup
    _r, first = _ask(convo.client, Q1)
    conv = _conversation_id(first)
    original = Message.objects.get(conversation_id=conv, role="user")
    _r, events = _ask(convo.client, "Tell me a joke", conv, edit_of=str(original.id))
    assert any(e == "refusal" for e, _d in events), events
    assert [m.content[:9] for m in _live(conv)] == [Q1[:9], "Answer 1:"]


# --------------------------------------------------------------------------- the checks
def test_the_checks(setup):
    convo, _model = setup
    _r, first = _ask(convo.client, Q1)
    conv = _conversation_id(first)
    question = Message.objects.get(conversation_id=conv, role="user")
    answer = Message.objects.get(conversation_id=conv, role="assistant")

    both, _e = _ask(convo.client, Q1, conv, regenerate_question=str(question.id), edit_of=str(question.id))
    assert both.status_code == 400

    not_a_question, _e = _ask(convo.client, Q1, conv, edit_of=str(answer.id))
    assert not_a_question.status_code == 404

    from tests.scenarios.harness import give_tokens, sign_up
    stranger = sign_up(email=f"item5-stranger-{uuid.uuid4().hex[:6]}@example.com")
    give_tokens(stranger, amount=50_000)
    theirs, _e = _ask(stranger.client, Q1, conv, regenerate_question=str(question.id))
    assert theirs.status_code == 404

    _ask(convo.client, Q1_EDITED, conv, edit_of=str(question.id))
    stale, _e = _ask(convo.client, Q1, conv, edit_of=str(question.id))
    assert stale.status_code == 409
    assert len(_live(conv)) == 2


def test_a_conversation_changed_after_the_check_is_reported_and_nothing_is_stored(setup):
    """The pipeline checks again inside the transaction that stores the new question (another tab may have won)."""
    convo, model = setup
    _r, first = _ask(convo.client, Q1)
    conv = _conversation_id(first)
    question = Message.objects.get(conversation_id=conv, role="user")
    Message.objects.filter(pk=question.pk).update(replaced_at="2026-11-19T10:00:00Z")   # another tab replaced it

    pipeline = ChatPipeline(router=ModelRouter(providers={"fake": model}), agents_enabled=False)
    events = list(pipeline.run(Q1_EDITED, owner=get_user_model().objects.get(email=convo.email),
                               conversation=question.conversation, edit_of=question))
    errors = [d for e, d in events if e == "error"]
    assert errors and errors[0]["code"] == "conversation_changed"
    assert errors[0]["message"] == "This conversation changed in another tab. Reload to see the latest."
    assert not Message.objects.filter(conversation_id=conv, content=Q1_EDITED).exists()


# --------------------------------------------------------------------------- every reader sees only live messages
def test_every_reader_shows_only_live_messages(setup):
    convo, _model = setup
    _r, first = _ask(convo.client, Q1)
    conv = _conversation_id(first)
    original = Message.objects.get(conversation_id=conv, role="user")
    _ask(convo.client, Q1_EDITED, conv, edit_of=str(original.id))
    client = convo.client

    detail = client.get(f"/v1/conversations/{conv}").json()
    assert [m["content"][:9] for m in detail["messages"]] == [Q1_EDITED[:9], "Answer 2:"]
    assert detail["messages"][0]["edited"] is True and detail["messages"][1]["edited"] is False

    listed = client.get("/v1/conversations").json()
    rows = listed if isinstance(listed, list) else listed["results"]
    assert next(r for r in rows if r["id"] == str(conv))["message_count"] == 2

    exported = client.post(f"/v1/conversations/{conv}/export", {"format": "json"}, format="json").json()
    assert [m["content"][:9] for m in exported["messages"]] == [Q1_EDITED[:9], "Answer 2:"]
    markdown = client.post(f"/v1/conversations/{conv}/export", {"format": "md"}, format="json").content.decode()
    assert "Pune" in markdown and "Hyderabad" not in markdown and "Answer 1" not in markdown

    token = client.post(f"/v1/conversations/{conv}/share", {}, format="json").json()["token"]
    shared = client.get(f"/v1/s/{token}").json()
    assert [m["content"][:9] for m in shared["messages"]] == [Q1_EDITED[:9], "Answer 2:"]


def test_a_same_key_replay_never_brings_back_a_replaced_answer(setup):
    convo, _model = setup
    key = uuid.uuid4().hex
    body = {"message": Q1, "idempotency_key": key}
    first = _events(convo.client.post("/v1/chat", body, format="json", HTTP_ACCEPT="text/event-stream"))
    conv = _conversation_id(first)
    question = Message.objects.get(conversation_id=conv, role="user")
    _ask(convo.client, Q1, conv, regenerate_question=str(question.id))

    replay = _events(convo.client.post("/v1/chat", body, format="json", HTTP_ACCEPT="text/event-stream"))
    assert not any(e == "token" and "Answer 1" in d.get("text", "") for e, d in replay), replay


# --------------------------------------------------------------------------- the live page learns the question's id
def test_the_question_event_carries_the_stored_id_before_any_answer_event(setup):
    convo, _model = setup
    _r, events = _ask(convo.client, Q1)
    names = [e for e, _d in events]
    assert names.count("question") == 1
    q = names.index("question")
    assert all(q < names.index(name) for name in ("plan", "token") if name in names)
    stored = Message.objects.get(conversation_id=_conversation_id(events), role="user")
    assert dict(events)["question"]["question_id"] == str(stored.id)


def test_a_regenerate_announces_the_same_question_id(setup):
    convo, _model = setup
    _r, first = _ask(convo.client, Q1)
    conv = _conversation_id(first)
    question = Message.objects.get(conversation_id=conv, role="user")
    _r, events = _ask(convo.client, Q1, conv, regenerate_question=str(question.id))
    assert dict(events)["question"]["question_id"] == str(question.id)


# --------------------------------------------------------------------------- billing unchanged: each answer once
def test_each_regenerate_and_edit_is_charged_once(setup):
    convo, _model = setup
    user = get_user_model().objects.get(email=convo.email)
    _r, first = _ask(convo.client, Q1)
    conv = _conversation_id(first)
    question = Message.objects.get(conversation_id=conv, role="user")
    _ask(convo.client, Q1, conv, regenerate_question=str(question.id))
    _ask(convo.client, Q1_EDITED, conv, edit_of=str(question.id))
    rows = TokenLedger.objects.filter(user=user, reason=TokenLedger.Reason.USAGE)
    assert rows.count() == 3 and len({r.idem_key for r in rows}) == 3

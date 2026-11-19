"""Command Centre item 6 (owner-approved 2026-11-19, SIGN-30): a founder's files stay on their questions after a reload,
and the screen and the model agree about which files a question reads.

D1 (a): a file belongs to the question it was sent with; an edit moves the original question's files to the edited
question; a regenerate moves nothing. D2 (a): a question sent without files reads only files sent with live questions
of its conversation (never files of turns an edit replaced, never files linked to no question). Also C-008-3's tests
#4 to #7. Offline: a fake model, real endpoints, nothing paid.
"""
from __future__ import annotations

import json
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from apps.billing.services import TokenService
from apps.conversations.models import Conversation, ConversationAttachment, Message
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline.pipeline import ChatPipeline

pytestmark = pytest.mark.django_db

SHOP = "The monthly rent for the shop is 48,500 rupees under the KESTREL clause of this lease."
WAREHOUSE = "The monthly rent for the warehouse is 91,000 rupees under the OSPREY clause of this lease."
ASK_SHOP = "Analyse the shop lease and give me a 90 day plan for the shop with a 5 lakh budget"
ASK_WAREHOUSE = "Analyse the warehouse lease and give me a 60 day plan for the warehouse with a 3 lakh budget"
FOLLOW_UP = "What is the monthly rent under each clause of this lease and when is it due"


@pytest.fixture
def read_files(monkeypatch):
    """Every file a question reads passes through attachment retrieval: record the files, per question."""
    import apps.knowledge.attachment_retrieval as retrieval

    original = retrieval.retrieve_attachment_segments
    seen: list[list[str]] = []

    def spy(*args, **kwargs):
        # The upload endpoint also calls retrieval (positionally); each test clears this before the question it checks.
        attachments = list(kwargs.pop("attachments", args[0] if args else []))
        seen.append(sorted(a.filename for a in attachments))
        return original(attachments, *args[1:], **kwargs)

    monkeypatch.setattr(retrieval, "retrieve_attachment_segments", spy)
    return seen


@pytest.fixture
def founder(monkeypatch):
    user = get_user_model().objects.create_user(email=f"item6-{uuid.uuid4().hex[:6]}@example.com", password="x")
    TokenService.ensure_signup_grant(user)
    monkeypatch.setattr("apps.pipeline.views.get_pipeline", lambda: ChatPipeline(
        router=ModelRouter(providers={"fake": FakeProvider()}), agents_enabled=False))
    client = APIClient()
    client.force_authenticate(user=user)
    return user, client


def _upload(client, name, text) -> str:
    res = client.post("/v1/attachments", {"file": SimpleUploadedFile(name, text.encode(), content_type="text/plain")},
                      format="multipart")
    assert res.status_code == 201, res.content
    return res.json()["id"]


def _chat(client, message, conversation_id=None, **extra) -> dict:
    body = {"message": message, **extra}
    if conversation_id:
        body["conversation_id"] = str(conversation_id)
    res = client.post("/v1/chat", body, format="json")
    assert res.status_code == 200, res.content
    raw = b"".join(c if isinstance(c, bytes) else c.encode() for c in res.streaming_content).decode()
    events: dict[str, list] = {}
    for block in raw.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in lines:
            events.setdefault(lines["event"], []).append(json.loads(lines.get("data", "{}")))
    return events


def _files_on(client, conversation_id) -> list[tuple[str, list[str]]]:
    detail = client.get(f"/v1/conversations/{conversation_id}").json()
    return [(m["content"][:20], [a["filename"] for a in m.get("attachments", [])])
            for m in detail["messages"] if m["role"] == "user"]


def _two_turns(client):
    shop = _upload(client, "shop_lease.txt", SHOP)
    first = _chat(client, ASK_SHOP, attachment_ids=[shop])
    conv = first["conversation"][0]["conversation_id"]
    warehouse = _upload(client, "warehouse_lease.txt", WAREHOUSE)
    _chat(client, ASK_WAREHOUSE, conv, attachment_ids=[warehouse])
    return conv


# --------------------------------------------------------------------------- D1: where a file belongs
def test_a_reload_shows_each_question_with_the_files_it_was_sent_with(founder):
    _user, client = founder
    conv = _two_turns(client)
    assert _files_on(client, conv) == [(ASK_SHOP[:20], ["shop_lease.txt"]), (ASK_WAREHOUSE[:20], ["warehouse_lease.txt"])]


def test_an_edit_moves_the_original_questions_files_to_the_edited_question(founder):
    _user, client = founder
    conv = _two_turns(client)
    original = Message.objects.get(conversation_id=conv, role="user", content=ASK_SHOP)
    _chat(client, ASK_SHOP.replace("90 day", "120 day"), conv, edit_of=str(original.id))
    assert _files_on(client, conv) == [(ASK_SHOP[:20], ["shop_lease.txt"])]
    edited = Message.objects.get(conversation_id=conv, content=ASK_SHOP.replace("90 day", "120 day"))
    assert ConversationAttachment.objects.get(filename="shop_lease.txt").message_id == edited.pk


def test_a_regenerate_moves_nothing(founder):
    _user, client = founder
    conv = _two_turns(client)
    question = Message.objects.get(conversation_id=conv, role="user", content=ASK_WAREHOUSE)
    _chat(client, ASK_WAREHOUSE, conv, regenerate_question=str(question.id))
    assert ConversationAttachment.objects.get(filename="warehouse_lease.txt").message_id == question.pk
    assert ConversationAttachment.objects.get(filename="shop_lease.txt").message.content == ASK_SHOP


# --------------------------------------------------------------------------- D2: which files a question reads
def test_a_follow_up_reads_the_files_its_conversation_shows(founder, read_files):
    _user, client = founder
    conv = _two_turns(client)
    read_files.clear()
    _chat(client, FOLLOW_UP, conv)
    assert read_files[-1] == ["shop_lease.txt", "warehouse_lease.txt"]


def test_after_an_edit_the_files_of_replaced_turns_are_not_read(founder, read_files):
    _user, client = founder
    conv = _two_turns(client)
    original = Message.objects.get(conversation_id=conv, role="user", content=ASK_SHOP)
    read_files.clear()
    _chat(client, ASK_SHOP.replace("90 day", "120 day"), conv, edit_of=str(original.id))
    assert read_files[-1] == ["shop_lease.txt"], "the edited question read a file from a turn the edit replaced"
    read_files.clear()
    _chat(client, FOLLOW_UP, conv)
    assert read_files[-1] == ["shop_lease.txt"], "a follow-up read a file the conversation no longer shows"


def test_the_pipelines_own_fallback_reads_only_files_on_live_questions(founder, read_files):
    """With no files passed in, the pipeline looks at the conversation itself: the same rule applies there."""
    user, client = founder
    conv = _two_turns(client)
    Message.objects.filter(conversation_id=conv, content=ASK_WAREHOUSE).update(replaced_at="2026-11-19T10:00:00Z")
    pipeline = ChatPipeline(router=ModelRouter(providers={"fake": FakeProvider()}), agents_enabled=False)
    read_files.clear()
    list(pipeline.run(FOLLOW_UP, owner=user, conversation=Conversation.objects.get(id=conv), attachments=[]))
    assert read_files[-1] == ["shop_lease.txt"]


def test_a_refused_send_leaves_its_file_unlinked_and_unread(founder, read_files):
    """C-008-3 #5. The safety screen refuses before the question is stored, so the file belongs to no question - and,
    shown on no question, it is not read later either (D2 a)."""
    _user, client = founder
    shop = _upload(client, "shop_lease.txt", SHOP)
    first = _chat(client, ASK_SHOP, attachment_ids=[shop])
    conv = first["conversation"][0]["conversation_id"]
    joke = _upload(client, "jokes.txt", "The monthly rent joke under the OSPREY clause of this lease.")
    refused = _chat(client, "Tell me a joke", conv, attachment_ids=[joke])
    assert "refusal" in refused
    assert ConversationAttachment.objects.get(filename="jokes.txt").message_id is None
    read_files.clear()
    _chat(client, FOLLOW_UP, conv)
    assert read_files[-1] == ["shop_lease.txt"]


def test_a_file_from_another_conversation_is_neither_linked_nor_read(founder, read_files):
    """C-008-3 #6, as the approved spec states it: not linked and not read."""
    _user, client = founder
    shop = _upload(client, "shop_lease.txt", SHOP)
    other = _chat(client, ASK_SHOP, attachment_ids=[shop])["conversation"][0]["conversation_id"]
    warehouse = _upload(client, "warehouse_lease.txt", WAREHOUSE)
    here = _chat(client, ASK_WAREHOUSE, attachment_ids=[warehouse])["conversation"][0]["conversation_id"]
    read_files.clear()
    _chat(client, FOLLOW_UP, here, attachment_ids=[shop])
    # The other conversation's file is dropped; the question still reads this conversation's own live file (D2 a).
    assert read_files[-1] == ["warehouse_lease.txt"], "a file belonging to another conversation was read"
    att = ConversationAttachment.objects.get(id=shop)
    assert str(att.conversation_id) == other and att.message.conversation_id == uuid.UUID(other)


# --------------------------------------------------------------------------- C-008-3 #4 and #7
def test_deleting_a_message_unlinks_its_files_and_deleting_the_conversation_deletes_them(founder):
    _user, client = founder
    conv = _two_turns(client)
    Message.objects.filter(conversation_id=conv, content=ASK_SHOP).delete()
    assert ConversationAttachment.objects.get(filename="shop_lease.txt").message_id is None
    Conversation.objects.filter(id=conv).delete()
    assert not ConversationAttachment.objects.filter(conversation_id=conv).exists()


def test_the_conversation_api_does_not_query_once_per_message(founder):
    _user, client = founder
    conv = _two_turns(client)
    with CaptureQueriesContext(connection) as small:
        client.get(f"/v1/conversations/{conv}")
    for i in range(4):
        fid = _upload(client, f"extra_{i}.txt", SHOP)
        _chat(client, f"{ASK_SHOP} number {i}", conv, attachment_ids=[fid])
    with CaptureQueriesContext(connection) as large:
        client.get(f"/v1/conversations/{conv}")
    assert len(large) == len(small), (len(small), len(large))


# --------------------------------------------------------------------------- C-008-3 #2 (the API half)
def test_an_images_thumbnail_comes_back_with_its_question(founder):
    user, client = founder
    conv = _two_turns(client)
    question = Message.objects.get(conversation_id=conv, content=ASK_SHOP)
    ConversationAttachment.objects.create(
        user=user, conversation_id=conv, message=question, filename="shopfront.png", content_type="image/png",
        file_size=10, is_image=True, thumbnail_data_uri="data:image/png;base64,iVBORw0KGgo=",
        file=SimpleUploadedFile("shopfront.png", b"x", content_type="image/png"))
    detail = client.get(f"/v1/conversations/{conv}").json()
    files = next(m for m in detail["messages"] if m["content"] == ASK_SHOP)["attachments"]
    image = next(f for f in files if f["filename"] == "shopfront.png")
    assert image["is_image"] is True and image["thumbnail_data_uri"] == "data:image/png;base64,iVBORw0KGgo="
    assert "file" not in image and "url" not in image, "the API returns metadata, never the file"

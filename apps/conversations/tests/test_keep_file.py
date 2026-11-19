"""KEEP-FILE-01 (owner-approved 2026-11-19, SIGN-31; CC_KEEP_FILE_SPEC.md): keep a chat file in your Documents, so your
future answers - in any conversation - and your agents can use it.

Consent is per file and explicit (the endpoint is called only when the founder chooses "keep"); the one existing path
`ingest_attachment_to_knowledge` does the work (private, owner-scoped, de-duplicated by content); photos and scans
cannot be kept yet; a kept document outlives the chat it came from. Offline: fake model and embedder, nothing paid.
"""
from __future__ import annotations

import io
import json
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.billing.services import TokenService
from apps.conversations.models import Conversation, ConversationAttachment
from apps.knowledge.models import Document
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline.pipeline import ChatPipeline

pytestmark = pytest.mark.django_db

LEASE = ("Shop lease, Koramangala. The monthly rent for the shop is 48,500 rupees under the KESTREL clause. "
         "The deposit is six months of rent, refundable within 30 days of handover.")


def _scan_pdf() -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.rect(72, 300, 400, 400, fill=1)     # a picture of a page: no text at all
    c.showPage()
    c.save()
    return buf.getvalue()


def _founder(monkeypatch=None, email=None):
    user = get_user_model().objects.create_user(email=email or f"keep-{uuid.uuid4().hex[:6]}@example.com", password="x")
    TokenService.ensure_signup_grant(user)
    client = APIClient()
    client.force_authenticate(user=user)
    return user, client


def _upload(client, name, data, content_type="text/plain") -> str:
    res = client.post("/v1/attachments", {"file": SimpleUploadedFile(name, data, content_type=content_type)},
                      format="multipart")
    assert res.status_code == 201, res.content
    return res.json()["id"]


def _keep(client, attachment_id):
    return client.post(f"/v1/attachments/{attachment_id}/keep", {}, format="json")


@pytest.fixture
def chat(monkeypatch):
    monkeypatch.setattr("apps.pipeline.views.get_pipeline", lambda: ChatPipeline(
        router=ModelRouter(providers={"fake": FakeProvider()}), agents_enabled=False))


def _ask(client, message, **extra) -> dict:
    res = client.post("/v1/chat", {"message": message, **extra}, format="json")
    assert res.status_code == 200, res.content
    raw = b"".join(c if isinstance(c, bytes) else c.encode() for c in res.streaming_content).decode()
    events: dict[str, list] = {}
    for block in raw.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in lines:
            events.setdefault(lines["event"], []).append(json.loads(lines.get("data", "{}")))
    return events


# --------------------------------------------------------------------------- keeping
def test_keeping_a_document_makes_one_private_indexed_document_of_yours():
    user, client = _founder()
    fid = _upload(client, "shop_lease.txt", LEASE.encode())
    res = _keep(client, fid)
    assert res.status_code == 200, res.content
    body = res.json()
    assert body["state"] == "kept" and body["already"] is False
    doc = Document.objects.get(id=body["document_id"])
    assert doc.owner_id == user.id and doc.visibility == Document.Visibility.PRIVATE
    assert doc.status == Document.Status.INDEXED and doc.chunks.exists()
    assert doc.source_attachment_id == uuid.UUID(fid)
    assert ConversationAttachment.objects.filter(id=fid).exists(), "the chat file must stay in its chat"


def test_nothing_is_kept_unless_the_founder_asks():
    """Consent: uploading and asking about a file keeps nothing (D2 a, "Just this chat")."""
    user, client = _founder()
    _upload(client, "shop_lease.txt", LEASE.encode())
    assert not Document.objects.filter(owner=user).exists()
    detail = client.get(f"/v1/attachments/{ConversationAttachment.objects.get(user=user).id}").json()
    assert detail["kept"]["state"] == "not_kept"


def test_keeping_the_same_file_twice_makes_one_document():
    user, client = _founder()
    first = _keep(client, _upload(client, "shop_lease.txt", LEASE.encode())).json()
    again = _keep(client, _upload(client, "shop_lease_copy.txt", LEASE.encode())).json()
    assert again["state"] == "kept" and again["document_id"] == first["document_id"]
    assert Document.objects.filter(owner=user).count() == 1


def test_keeping_it_again_says_already_kept():
    _user, client = _founder()
    fid = _upload(client, "shop_lease.txt", LEASE.encode())
    _keep(client, fid)
    again = _keep(client, fid).json()
    assert again["state"] == "kept" and again["already"] is True


# --------------------------------------------------------------------------- who
def test_another_founder_can_neither_keep_your_file_nor_find_your_document(chat):
    _owner, owner_client = _founder()
    fid = _upload(owner_client, "shop_lease.txt", LEASE.encode())
    _keep(owner_client, fid)
    _stranger, stranger_client = _founder()
    assert _keep(stranger_client, fid).status_code == 404
    events = _ask(stranger_client, "What is the monthly rent for the shop under the KESTREL clause?")
    cited = json.dumps(events.get("citation", []) + events.get("done", []), ensure_ascii=False)
    assert "KESTREL" not in cited and "shop_lease" not in cited


# --------------------------------------------------------------------------- what cannot be kept yet
def test_a_photo_cannot_be_kept_yet():
    user, client = _founder()
    att = ConversationAttachment.objects.create(user=user, filename="shopfront.png", content_type="image/png",
                                                file_size=10, is_image=True,
                                                file=SimpleUploadedFile("shopfront.png", b"x", content_type="image/png"))
    res = _keep(client, att.id)
    assert res.status_code == 422 and res.json()["message"] == "Photos can't be kept yet."
    assert not Document.objects.filter(owner=user).exists()


def test_a_scan_cannot_be_kept_yet():
    user, client = _founder()
    fid = _upload(client, "scanned_lease.pdf", _scan_pdf(), "application/pdf")
    res = _keep(client, fid)
    assert res.status_code == 422 and res.json()["message"] == "Scans can't be kept yet — SALAAR can't read them."
    assert not Document.objects.filter(owner=user).exists()


# --------------------------------------------------------------------------- after keeping
def test_a_kept_file_is_used_by_a_question_in_another_conversation(chat, monkeypatch):
    """The point of keeping: a later question elsewhere, with no file attached, finds it through document search."""
    seen: list[str] = []
    import apps.knowledge.retrieval as retrieval
    original = retrieval.retrieve

    def spy(*args, **kwargs):
        result = original(*args, **kwargs)
        for item in (getattr(result, "evidence", None) or (result if isinstance(result, list) else []) or []):
            seen.append(getattr(item, "title", ""))
        return result

    monkeypatch.setattr(retrieval, "retrieve", spy)
    _user, client = _founder()
    _keep(client, _upload(client, "shop_lease.txt", LEASE.encode()))
    # A question that gets a full answer (a clarifying reply searches nothing), in a new conversation, with no file.
    _ask(client, "Analyse my shop lease under the KESTREL clause and give me a 90 day plan for the shop in Bengaluru "
                 "with a 5 lakh budget")
    assert "shop_lease.txt" in seen, f"document search found {seen}"


def test_deleting_the_chat_keeps_the_document_and_deleting_the_document_takes_it_out_of_search():
    user, client = _founder()
    fid = _upload(client, "shop_lease.txt", LEASE.encode())
    conv = Conversation.objects.create(user=user, title="t")
    ConversationAttachment.objects.filter(id=fid).update(conversation=conv)
    doc_id = _keep(client, fid).json()["document_id"]
    conv.delete()
    doc = Document.objects.get(id=doc_id)
    assert doc.status == Document.Status.INDEXED and doc.source_attachment_id is None
    assert client.delete(f"/v1/documents/{doc_id}").status_code in (200, 202, 204)
    doc.refresh_from_db()
    assert doc.status != Document.Status.INDEXED and not doc.chunks.exists()


def test_the_conversation_and_the_documents_list_say_a_file_is_kept(chat):
    user, client = _founder()
    fid = _upload(client, "shop_lease.txt", LEASE.encode())
    events = _ask(client, "Analyse my shop lease and give me a 90 day plan with a 5 lakh budget", attachment_ids=[fid])
    conv = events["conversation"][0]["conversation_id"]
    _keep(client, fid)
    files = [a for m in client.get(f"/v1/conversations/{conv}").json()["messages"] for a in m.get("attachments", [])]
    assert files and files[0]["kept"]["state"] == "kept"
    listed = client.get("/v1/documents").json()
    rows = listed if isinstance(listed, list) else listed.get("results", listed.get("documents", []))
    assert any(r["title"] == "shop_lease.txt" and r["from_chat"] is True for r in rows), rows

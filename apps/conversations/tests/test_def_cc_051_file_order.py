"""DEF-CC-051 (SIGN-46, CC_FINISH_SPEC.md 4): after a reload, a question's files are listed in the order the founder
picked them, not the order their uploads finished.

The page sends `attachment_ids` in the order the files were picked. Before the fix the stored files came back sorted by
`created_at` (upload finish), so a big file picked first but finishing last moved to the end after a reload. Real upload
and /v1/chat endpoints, fake model: no paid calls.
"""
import io

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.billing.services import TokenService
from apps.conversations.models import ConversationAttachment


def _pdf(line: str) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO(); c = canvas.Canvas(buf); c.drawString(72, 750, line); c.showPage(); c.save()
    return buf.getvalue()


@pytest.fixture
def client(db):
    u = get_user_model().objects.create_user(email="def-cc-051@example.com", password="x")
    TokenService.ensure_signup_grant(u)
    api = APIClient(); api.force_authenticate(user=u)
    return api


def _upload(client, name):
    res = client.post("/v1/attachments", {"file": SimpleUploadedFile(name, _pdf(f"{name}: rent is Rs 18,000."),
                                                                      content_type="application/pdf")}, format="multipart")
    assert res.status_code == 201, res.content
    return res.json()["id"]


def _ask(client, ids):
    res = client.post("/v1/chat", {"message": "What is the rent?", "attachment_ids": ids}, format="json")
    raw = b"".join(res.streaming_content).decode()
    return next(line for line in raw.splitlines() if '"conversation_id"' in line).split('"conversation_id": "')[1][:36]


def _restored(client, conv):
    detail = client.get(f"/v1/conversations/{conv}").json()
    return [a["filename"] for m in detail["messages"] if m["role"] == "user" for a in m["attachments"]]


def test_files_come_back_in_the_order_they_were_picked(client):
    first_done = _upload(client, "finished_first.pdf")     # its upload finished first...
    second_done = _upload(client, "finished_second.pdf")
    conv = _ask(client, [second_done, first_done])           # ...but the founder picked the other one first
    assert _restored(client, conv) == ["finished_second.pdf", "finished_first.pdf"]


def test_three_files_keep_the_pick_order(client):
    ids = [_upload(client, f"file_{n}.pdf") for n in ("a", "b", "c")]
    conv = _ask(client, [ids[2], ids[0], ids[1]])
    assert _restored(client, conv) == ["file_c.pdf", "file_a.pdf", "file_b.pdf"]


def test_older_files_without_a_position_keep_the_upload_order(client):
    ids = [_upload(client, f"old_{n}.pdf") for n in ("a", "b")]
    conv = _ask(client, [ids[1], ids[0]])
    ConversationAttachment.objects.filter(id__in=ids).update(position=0)    # as rows saved before this field
    assert _restored(client, conv) == ["old_a.pdf", "old_b.pdf"]

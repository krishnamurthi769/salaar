"""DEF-CC-008: files sent with a message belong to that message, and survive restoration.

Before the fix every ConversationAttachment kept `message_id = NULL`: the file was tied to the
conversation only, so a restored thread could not show which turn a file was sent with (the
chips vanished on refresh). These tests go through the real upload endpoint, the real /v1/chat
SSE endpoint (fake LLM — no paid calls) and the real conversation detail endpoint.
"""
import io
import json

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.billing.services import TokenService
from apps.conversations.models import ConversationAttachment, Message


def _pdf_bytes() -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 750, "TiffinBox plan: subscription price is Rs 3,200 per month.")
    c.showPage()
    c.save()
    return buf.getvalue()


def _xlsx_bytes() -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Month", "Subscribers"])
    ws.append([1, 60])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_user(email):
    u = get_user_model().objects.create_user(email=email, password="x")
    TokenService.ensure_signup_grant(u)
    return u


def _client(user) -> APIClient:
    api = APIClient()
    api.force_authenticate(user=user)
    return api


@pytest.fixture
def user(db):
    return _make_user("msg-attach@example.com")


@pytest.fixture
def client(user):
    return _client(user)


def _upload(client, name, data, content_type) -> str:
    res = client.post("/v1/attachments",
                      {"file": SimpleUploadedFile(name, data, content_type=content_type)},
                      format="multipart")
    assert res.status_code == 201, res.content
    return res.json()["id"]


def _chat(client, message, *, conversation_id=None, attachment_ids=None) -> dict[str, list]:
    body = {"message": message}
    if conversation_id:
        body["conversation_id"] = conversation_id
    if attachment_ids is not None:
        body["attachment_ids"] = attachment_ids
    res = client.post("/v1/chat", body, format="json")
    assert res.status_code == 200, res.content
    raw = b"".join(res.streaming_content).decode()
    events: dict[str, list] = {}
    for block in raw.split("\n\n"):
        lines = block.strip().splitlines()
        if len(lines) >= 2 and lines[0].startswith("event: ") and lines[1].startswith("data: "):
            events.setdefault(lines[0][7:], []).append(json.loads(lines[1][6:]))
    assert "conversation" in events, raw[:500]
    return events


def _upload_pair(client) -> list[str]:
    return [
        _upload(client, "Business_Plan.pdf", _pdf_bytes(), "application/pdf"),
        _upload(client, "Financials.xlsx", _xlsx_bytes(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ]


@pytest.mark.django_db
def test_explicit_attachments_are_linked_to_the_message_they_were_sent_with(client):
    ids = _upload_pair(client)
    events = _chat(client, "Analyse my business model.", attachment_ids=ids)
    conv_id = events["conversation"][0]["conversation_id"]

    user_msg = Message.objects.get(conversation_id=conv_id, role="user")
    linked = set(ConversationAttachment.objects.filter(message=user_msg)
                 .values_list("id", flat=True))
    assert {str(i) for i in linked} == set(ids)


@pytest.mark.django_db
def test_restored_conversation_returns_attachments_on_the_right_message(client):
    ids = _upload_pair(client)
    conv_id = _chat(client, "Analyse my business model.",
                    attachment_ids=ids)["conversation"][0]["conversation_id"]

    detail = client.get(f"/v1/conversations/{conv_id}").json()
    user_msgs = [m for m in detail["messages"] if m["role"] == "user"]
    assistant_msgs = [m for m in detail["messages"] if m["role"] == "assistant"]
    assert len(user_msgs) == 1
    restored = user_msgs[0]["attachments"]
    assert [a["filename"] for a in restored] == ["Business_Plan.pdf", "Financials.xlsx"]
    assert [a["id"] for a in restored] == ids
    for a in restored:
        # Metadata only - never the file itself. KEEP-FILE-01 (SIGN-31) adds "kept": a status, not file content.
        # DEF-CC-050 (SIGN-35) adds "keepable": whether it can be kept (a scan cannot), also a status.
        assert set(a) == {"id", "filename", "content_type", "file_size", "is_image",
                          "thumbnail_data_uri", "kept", "keepable"}
        assert a["is_image"] is False and a["thumbnail_data_uri"] == ""
        assert a["file_size"] > 0
    # Answers never carry the person's files.
    assert all(m["attachments"] == [] for m in assistant_msgs)


@pytest.mark.django_db
def test_follow_up_without_files_is_not_given_the_earlier_files(client):
    ids = _upload_pair(client)
    conv_id = _chat(client, "Analyse my business model.",
                    attachment_ids=ids)["conversation"][0]["conversation_id"]
    _chat(client, "Now summarise the risks.", conversation_id=conv_id)

    detail = client.get(f"/v1/conversations/{conv_id}").json()
    first, second = [m for m in detail["messages"] if m["role"] == "user"]
    assert [a["id"] for a in first["attachments"]] == ids
    assert second["attachments"] == []


@pytest.mark.django_db
def test_a_file_already_sent_is_not_re_pointed_to_a_later_message(client):
    ids = _upload_pair(client)
    conv_id = _chat(client, "Analyse my business model.",
                    attachment_ids=ids)["conversation"][0]["conversation_id"]
    first_user = Message.objects.get(conversation_id=conv_id, role="user")

    _chat(client, "Look at the plan again.", conversation_id=conv_id, attachment_ids=ids[:1])

    att = ConversationAttachment.objects.get(id=ids[0])
    assert att.message_id == first_user.id


@pytest.mark.django_db
def test_new_files_on_a_later_turn_link_to_that_later_turn(client):
    first_ids = _upload_pair(client)
    conv_id = _chat(client, "Analyse my business model.",
                    attachment_ids=first_ids)["conversation"][0]["conversation_id"]
    later_id = _upload(client, "Pitch.pdf", _pdf_bytes(), "application/pdf")
    _chat(client, "And this deck?", conversation_id=conv_id, attachment_ids=[later_id])

    detail = client.get(f"/v1/conversations/{conv_id}").json()
    first, second = [m for m in detail["messages"] if m["role"] == "user"]
    assert [a["id"] for a in first["attachments"]] == first_ids
    assert [a["filename"] for a in second["attachments"]] == ["Pitch.pdf"]


@pytest.mark.django_db
def test_another_user_cannot_read_the_conversation_or_link_the_file(client, user):
    ids = _upload_pair(client)
    conv_id = _chat(client, "Analyse my business model.",
                    attachment_ids=ids)["conversation"][0]["conversation_id"]

    intruder = _client(_make_user("intruder@example.com"))
    assert intruder.get(f"/v1/conversations/{conv_id}").status_code == 404

    # Sending someone else's attachment id links nothing to the intruder's message.
    foreign_id = _upload(client, "Private.pdf", _pdf_bytes(), "application/pdf")
    intruder_conv = _chat(intruder, "Read this.",
                          attachment_ids=[foreign_id])["conversation"][0]["conversation_id"]
    att = ConversationAttachment.objects.get(id=foreign_id)
    assert att.message_id is None
    assert att.user_id == user.id
    detail = intruder.get(f"/v1/conversations/{intruder_conv}").json()
    assert all(m["attachments"] == [] for m in detail["messages"])


@pytest.mark.django_db
def test_the_public_share_view_does_not_expose_attachments(client):
    ids = _upload_pair(client)
    conv_id = _chat(client, "Analyse my business model.",
                    attachment_ids=ids)["conversation"][0]["conversation_id"]
    share = client.post(f"/v1/conversations/{conv_id}/share", {}, format="json")
    assert share.status_code in (200, 201), share.content
    public = APIClient().get(f"/v1/s/{share.json()['token']}")
    assert public.status_code == 200
    assert all("attachments" not in m for m in public.json()["messages"])

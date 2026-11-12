"""Regression: conversations with document attachments must not crash the pipeline.

The attachment classifier in ChatPipeline.run used `Path(...)` without importing it, so every
non-image attachment (PDF, XLSX, CSV, …) raised NameError before any answer was produced. These
tests run real PDF / XLSX files through the real upload endpoint and the real pipeline (fake LLM
provider — no paid calls).
"""
import io

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.billing.services import TokenService
from apps.conversations.models import ConversationAttachment
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline.pipeline import ChatPipeline


@pytest.fixture
def user(db):
    u = get_user_model().objects.create_user(email="attach-conv@example.com", password="x")
    TokenService.ensure_signup_grant(u)
    return u


@pytest.fixture
def client(user):
    api = APIClient()
    api.force_authenticate(user=user)
    return api


def _pdf_bytes() -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 750, "Launch budget for the Yadgir pilot is 7 lakh rupees.")
    c.showPage()
    c.save()
    return buf.getvalue()


def _xlsx_bytes() -> bytes:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Revenue"
    ws.append(["Month", "Orders", "Revenue"])
    ws.append(["M1", 500, 150000])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _upload(client, name, data, content_type) -> ConversationAttachment:
    res = client.post("/v1/attachments",
                      {"file": SimpleUploadedFile(name, data, content_type=content_type)},
                      format="multipart")
    assert res.status_code == 201, res.content
    return ConversationAttachment.objects.get(id=res.json()["id"])


def _run(user, text, attachments=None):
    pipeline = ChatPipeline(router=ModelRouter(providers={"fake": FakeProvider()}), verify_enabled=False)
    return list(pipeline.run(text, owner=user, attachments=attachments or []))


def _assert_completed(events):
    kinds = [e for e, _ in events]
    assert "done" in kinds, f"pipeline did not finish: {kinds}"
    errors = [d for e, d in events if e == "error"]
    assert not errors, f"unexpected error events: {errors}"


@pytest.mark.django_db
def test_pdf_attachment_conversation_completes_and_cites_the_pdf(client, user):
    pdf = _upload(client, "Business-Plan.pdf", _pdf_bytes(), "application/pdf")
    events = _run(user, "What is the launch budget in my business plan?", [pdf])
    _assert_completed(events)
    citations = [d for e, d in events if e == "citation"]
    assert any("Business-Plan.pdf" in (c.get("title") or "") for c in citations)


@pytest.mark.django_db
def test_xlsx_attachment_conversation_completes_and_cites_the_sheet(client, user):
    xlsx = _upload(client, "Model.xlsx", _xlsx_bytes(),
                   "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    events = _run(user, "What revenue does my spreadsheet show for M1?", [xlsx])
    _assert_completed(events)
    citations = [d for e, d in events if e == "citation"]
    assert any("Model.xlsx" in (c.get("title") or "") for c in citations)


@pytest.mark.django_db
def test_pdf_and_xlsx_together_cite_both_files(client, user):
    pdf = _upload(client, "Business-Plan.pdf", _pdf_bytes(), "application/pdf")
    xlsx = _upload(client, "Model.xlsx", _xlsx_bytes(),
                   "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    events = _run(user, "Compare the budget in the plan with the revenue in the model", [pdf, xlsx])
    _assert_completed(events)
    titles = " ".join(d.get("title") or "" for e, d in events if e == "citation")
    assert "Business-Plan.pdf" in titles and "Model.xlsx" in titles


@pytest.mark.django_db
def test_plain_text_conversation_still_completes(user):
    _assert_completed(_run(user, "What should I check before signing a commercial kitchen lease?"))

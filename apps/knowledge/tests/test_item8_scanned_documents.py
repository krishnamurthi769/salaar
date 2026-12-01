"""Item 8 (SIGN-46, CC_FINISH_SPEC.md 2): a scanned PDF is read with Sarvam Document AI "Parse" when the founder asks.

Before: a scan (pictures of pages) had no readable text, and a question about it alone stopped with "could not be
read". Now its pages are read once (job: submit, poll, results), kept on the file page by page, and the question is
answered from them. Sarvam's real response shape (blocks with reading_order, per page) was confirmed on a fictional
1-page scan (paid probe, ₹0.50). These tests never touch the network: a fake HTTP transport and a fake parse.
"""
import io
import json

import httpx
import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.knowledge import sarvam_parse

RESULTS = {"job_id": "j1", "status": "completed", "documents": [{"filename": "scan.pdf", "pages": [
    {"page_num": 1, "status": "completed", "blocks": [
        {"block_id": "p1-b2", "text": "1. Monthly rent is Rs 48,000, due on the 5th.", "reading_order": 2},
        {"block_id": "p1-b1", "text": "SAMPLE LEASE AGREEMENT", "reading_order": 1}]},
    {"page_num": 2, "status": "completed", "blocks": [
        {"block_id": "p2-b1", "text": "2. The deposit is six months of rent, Rs 2,88,000.", "reading_order": 1}]}]}]}


def _scan_pdf(pages=2) -> bytes:
    from PIL import Image
    imgs = [Image.new("RGB", (300, 400), c) for c in ["white", "lightgrey", "white", "grey"] * 10][:pages]
    buf = io.BytesIO(); imgs[0].save(buf, "PDF", save_all=True, append_images=imgs[1:])
    return buf.getvalue()


# ------------------------------------------------------------------ the client
def _transport(states=("pending", "running", "completed"), results=RESULTS, submit_code=201):
    calls = {"submit": 0, "status": 0, "results": 0, "form": None}
    seq = iter(states[1:])

    def handler(request: httpx.Request):
        path = request.url.path
        assert request.headers.get("api-subscription-key") == "test-key"
        if path.endswith("/job/parse"):
            calls["submit"] += 1
            calls["form"] = request.content
            return httpx.Response(submit_code, json={"job_id": "j1", "status": states[0]})
        if path.endswith("/status"):
            calls["status"] += 1
            return httpx.Response(200, json={"job_id": "j1", "status": next(seq, states[-1])})
        if path.endswith("/results"):
            calls["results"] += 1
            return httpx.Response(200, json=results)
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler)), calls


def test_submit_poll_and_read_pages_in_reading_order():
    client, calls = _transport()
    out = sarvam_parse.parse_pdf(_scan_pdf(), filename="scan.pdf", api_key="test-key", client=client, poll_s=0)
    assert out["pages"] == [(1, "SAMPLE LEASE AGREEMENT\n1. Monthly rent is Rs 48,000, due on the 5th."),
                            (2, "2. The deposit is six months of rent, Rs 2,88,000.")]
    assert calls["submit"] == 1 and calls["status"] == 2 and calls["results"] == 1
    assert b'name="language"' in calls["form"] and b"en-IN" in calls["form"] and b'name="output_format"' in calls["form"]


@pytest.mark.parametrize("states,submit_code", [(("pending", "failed"), 201), (("pending", "rejected"), 201), (("pending",), 500)])
def test_a_failed_job_raises(states, submit_code):
    client, _ = _transport(states=states, submit_code=submit_code)
    with pytest.raises(sarvam_parse.ParseError):
        sarvam_parse.parse_pdf(_scan_pdf(), filename="scan.pdf", api_key="test-key", client=client, poll_s=0)


def test_a_job_that_never_finishes_times_out():
    client, _ = _transport(states=("pending", "running", "running"))
    with pytest.raises(sarvam_parse.ParseError, match="timed out"):
        sarvam_parse.parse_pdf(_scan_pdf(), filename="scan.pdf", api_key="test-key", client=client, poll_s=0,
                               timeout_s=0)


def test_only_the_first_twenty_pages_are_sent():
    body, sent, total = sarvam_parse.first_pages(_scan_pdf(25), 20)
    from pypdf import PdfReader
    assert (sent, total) == (20, 25) and len(PdfReader(io.BytesIO(body)).pages) == 20


# ------------------------------------------------------------------ in the pipeline
@pytest.fixture
def setup(db, settings):
    from apps.billing.services import TokenService
    settings.LLM_PROVIDERS = {**settings.LLM_PROVIDERS, "sarvam": {**settings.LLM_PROVIDERS.get("sarvam", {}), "api_key": "test-key"}}
    settings.SARVAM_DOC_AI_ENABLED = True
    user = get_user_model().objects.create_user(email="item8@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(user)
    api = APIClient(); api.force_authenticate(user=user)
    return user, api


def _upload(api, pages=2):
    from apps.conversations.models import ConversationAttachment
    res = api.post("/v1/attachments", {"file": SimpleUploadedFile("scan.pdf", _scan_pdf(pages), content_type="application/pdf")},
                   format="multipart")
    assert res.status_code == 201, res.content
    assert res.json()["readable_pages"] == 0, "precondition: a scan"
    return ConversationAttachment.objects.get(id=res.json()["id"])


def _ask(user, att):
    from apps.llm.providers.fake import FakeProvider
    from apps.llm.router import ModelRouter
    from apps.pipeline.pipeline import ChatPipeline
    router = ModelRouter(providers={"fake": FakeProvider(reply="The rent is Rs 48,000 a month, due on the 5th [1].")})
    return list(ChatPipeline(router=router, verify_enabled=True).run("What is the rent?", owner=user, attachments=[att]))


def test_a_scan_is_read_kept_and_answered(setup, monkeypatch):
    user, api = setup
    att = _upload(api)
    calls = []

    def fake_parse(data, *, filename, api_key, max_pages=20, **kw):
        calls.append((filename, api_key, max_pages))
        return {"pages": [(1, "Monthly rent is Rs 48,000, due on the 5th."), (2, "The deposit is Rs 2,88,000.")],
                "sent": 2, "total": 2}

    monkeypatch.setattr(sarvam_parse, "parse_pdf", fake_parse)
    events = _ask(user, att)
    assert not [d for e, d in events if e == "error" and d.get("code") == "document_unreadable"], "still unreadable"
    progress = [d.get("message") for e, d in events if e == "lifecycle" and d.get("step") == "reading_scan"]
    assert progress == ["Reading your scanned file (2 pages)…"]
    att.refresh_from_db()
    assert [(s["page"], s["method"]) for s in att.segments] == [(1, "sarvam_parse"), (2, "sarvam_parse")]
    assert "Rs 48,000" in att.extracted_text
    cites = [d for e, d in events if e == "citation" and not d.get("none")]
    assert cites and all("page" in (c.get("title") or "") for c in cites), cites
    # Read once: a second question reuses the kept pages.
    _ask(user, att)
    assert len(calls) == 1 and calls[0] == ("scan.pdf", "test-key", 20)


def test_pages_past_the_cap_are_said_not_hidden(setup, monkeypatch, settings):
    user, api = setup
    settings.SARVAM_PARSE_MAX_PAGES = 2
    att = _upload(api, pages=3)
    monkeypatch.setattr(sarvam_parse, "parse_pdf", lambda data, **kw: {
        "pages": [(1, "Page one text here."), (2, "Page two text here.")], "sent": 2, "total": 3})
    _ask(user, att)
    att.refresh_from_db()
    assert [(s["page"], bool(s["text"])) for s in att.segments] == [(1, True), (2, True), (3, False)]
    assert att.segments[-1]["needs_ocr"] is True


def test_if_sarvam_fails_the_file_is_unreadable_as_before(setup, monkeypatch):
    user, api = setup
    att = _upload(api)

    def broken(*a, **kw):
        raise sarvam_parse.ParseError("job failed")

    monkeypatch.setattr(sarvam_parse, "parse_pdf", broken)
    events = _ask(user, att)
    assert [d for e, d in events if e == "error" and d.get("code") == "document_unreadable"]


def test_without_a_sarvam_key_nothing_is_sent(setup, monkeypatch, settings):
    user, api = setup
    settings.LLM_PROVIDERS = {**settings.LLM_PROVIDERS, "sarvam": {**settings.LLM_PROVIDERS["sarvam"], "api_key": ""}}
    att = _upload(api)
    monkeypatch.setattr(sarvam_parse, "parse_pdf", lambda *a, **k: pytest.fail("Sarvam was called without a key"))
    events = _ask(user, att)
    assert [d for e, d in events if e == "error" and d.get("code") == "document_unreadable"]

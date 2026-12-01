"""DEF-CC-039 (Critical): a document with no readable text was silently ignored.

The owner attached "Next step.pdf", a PDF of pictures of pages with no text in it. Chat uploads do not run OCR, so
both pages were stored empty; retrieval found nothing; the model was given the no-documents prompt, was paid, and
answered "you have not provided any document". The footer said "none of your documents matched".

Now (owner's choice: accept with a warning):
- the upload says how many of the file's parts have readable text, and the chip warns;
- when nothing attached to the message is readable, the pipeline stops before any model call, with no charge, and
  says which file could not be read;
- when some of it is readable, the answer goes ahead, and the model and the founder are told which file was skipped;
- the footer separates "could not read" from "nothing matched".

Fake provider and fake embedder only: no paid calls.
"""
import io
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.billing.models import TokenLedger
from apps.billing.services import TokenService
from apps.conversations.models import Conversation, ConversationAttachment, Message
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline.pipeline import ChatPipeline

REPO = Path(__file__).resolve().parents[3]
SCAN = "Next step.pdf"
NOTICE_MARK = "could not be read"


@pytest.fixture
def user(db):
    u = get_user_model().objects.create_user(email="def-cc-039@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(u)
    return u


@pytest.fixture
def client(user):
    api = APIClient()
    api.force_authenticate(user=user)
    return api


def _scan_pdf() -> bytes:
    """Two pages that are pictures only, like a PDF printed from photos: no fonts, no text layer."""
    from PIL import Image

    pages = [Image.new("RGB", (300, 400), colour) for colour in ("white", "lightgrey")]
    buf = io.BytesIO()
    pages[0].save(buf, "PDF", save_all=True, append_images=pages[1:])
    return buf.getvalue()


def _text_pdf() -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 750, "Monthly rent for the Koramangala kitchen is 18,000 rupees.")
    c.showPage()
    c.save()
    return buf.getvalue()


def _upload(client, name, data):
    res = client.post("/v1/attachments", {"file": SimpleUploadedFile(name, data, content_type="application/pdf")},
                      format="multipart")
    assert res.status_code == 201, res.content
    return res.json(), ConversationAttachment.objects.get(id=res.json()["id"])


class CountingRouter(ModelRouter):
    """The fake provider, with every model call counted and every prompt kept."""

    def __init__(self):
        super().__init__(providers={"fake": FakeProvider()})
        self.calls = 0
        self.prompts: list[str] = []

    def _note(self, messages):
        self.calls += 1
        self.prompts.append("\n".join(m.text_content for m in messages))

    def complete(self, messages, **kwargs):
        self._note(messages)
        return super().complete(messages, **kwargs)

    def stream(self, messages, **kwargs):
        self._note(messages)
        return super().stream(messages, **kwargs)


def _run(user, text, *, attachments=None, conversation=None):
    router = CountingRouter()
    pipeline = ChatPipeline(router=router, verify_enabled=False)
    events = list(pipeline.run(text, owner=user, conversation=conversation, attachments=attachments or []))
    return router, events


def _of(events, kind):
    return [d for e, d in events if e == kind]


# ------------------------------------------------------------------------------------------------ upload


def test_the_upload_says_a_scan_has_no_readable_text(client):
    data, _ = _upload(client, SCAN, _scan_pdf())
    assert data["pages"] == 2
    assert data["readable_pages"] == 0


def test_the_upload_says_a_text_pdf_is_readable(client):
    data, _ = _upload(client, "lease.pdf", _text_pdf())
    assert data["pages"] == 1
    assert data["readable_pages"] == 1


# ------------------------------------------------------------------------------- the owner's case


@pytest.mark.django_db
def test_a_message_whose_only_document_is_unreadable_stops_before_any_model_call(client, user):
    _, scan = _upload(client, SCAN, _scan_pdf())
    conversation = Conversation.objects.create(user=user, title="Next step")
    ledger_before = TokenLedger.objects.filter(user=user).count()

    router, events = _run(user, "Analyis this and tell what is about?", attachments=[scan],
                          conversation=conversation)

    assert router.calls == 0, "no model may be paid for a question about a file nobody can read"
    assert TokenLedger.objects.filter(user=user).count() == ledger_before
    errors = _of(events, "error")
    assert [e["code"] for e in errors] == ["document_unreadable"]
    assert SCAN in errors[0]["message"]
    assert "no text" in errors[0]["message"]
    assert errors[0]["files"] == [SCAN]
    assert _of(events, "done")[-1]["status"] == "unreadable"

    stored = Message.objects.filter(conversation=conversation, role="assistant").order_by("-seq").first()
    assert stored is not None and SCAN in stored.content
    assert "not provided" not in stored.content


# ------------------------------------------------------------------------------- partly readable


@pytest.mark.django_db
def test_a_readable_document_is_still_answered_and_the_unreadable_one_is_named(client, user):
    _, lease = _upload(client, "lease.pdf", _text_pdf())
    _, scan = _upload(client, SCAN, _scan_pdf())

    router, events = _run(user, "What is the monthly rent?", attachments=[lease, scan])

    assert router.calls >= 1
    assert _of(events, "done")[-1]["status"] == "done"
    warnings = [w for w in _of(events, "warning") if w.get("code") == "document_unreadable"]
    assert len(warnings) == 1 and warnings[0]["files"] == [SCAN]
    composer_prompt = router.prompts[-1]
    assert SCAN in composer_prompt and NOTICE_MARK in composer_prompt
    assert _of(events, "done")[-1]["provenance"]["unreadable"] == [SCAN]


@pytest.mark.django_db
def test_a_scan_carried_in_the_conversation_is_named_to_the_model_not_hidden(client, user):
    """A follow-up with no new attachment reuses the conversation's files. It is answered (nothing was attached to
    this message), but the model is told the scan could not be read, instead of being told to say nothing."""
    _, scan = _upload(client, SCAN, _scan_pdf())
    conversation = Conversation.objects.create(user=user, title="Next step")
    # Item 6 (SIGN-30, D2 a): a follow-up reads the files sent with the conversation's live questions, so the scan is
    # sent with an earlier question, as it is in the app. (A file on no question is no longer read.)
    from apps.conversations.services import append_message
    sent_with = append_message(conversation=conversation, role="user", content="Here is my business plan.")
    scan.conversation = conversation
    scan.message = sent_with
    scan.save(update_fields=["conversation", "message"])

    router, events = _run(user, "What should I do next with this plan?", conversation=conversation)

    assert router.calls >= 1
    composer_prompt = router.prompts[-1]
    assert SCAN in composer_prompt and NOTICE_MARK in composer_prompt
    assert "Do NOT mention sources, documents" not in composer_prompt
    assert _of(events, "done")[-1]["provenance"]["unreadable"] == [SCAN]


@pytest.mark.django_db
def test_a_readable_document_alone_behaves_as_before(client, user):
    _, lease = _upload(client, "lease.pdf", _text_pdf())

    router, events = _run(user, "What is the monthly rent?", attachments=[lease])

    assert router.calls >= 1
    assert not [w for w in _of(events, "warning") if w.get("code") == "document_unreadable"]
    assert NOTICE_MARK not in router.prompts[-1]
    assert _of(events, "done")[-1]["provenance"]["unreadable"] == []


# ------------------------------------------------------------------------------------- the interface

NODE = shutil.which("node")
CHAT_JS = (REPO / "frontend" / "assets" / "chat.js").read_text(encoding="utf-8")


def _function_source(name: str) -> str:
    match = re.search(rf"(?ms)^function {name}\(.*?^}}\n", CHAT_JS)
    assert match, f"{name} not found in chat.js"
    return match.group(0)


def _call(name: str, argument) -> str:
    helpers = _function_source("humanSize") if name == "attachmentMeta" else ""
    script = helpers + _function_source(name) + f"\nprocess.stdout.write(JSON.stringify({name}({json.dumps(argument)})));"
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.skipif(NODE is None, reason="Node is not installed")
class TestTheInterface:
    # Master prompt item 2 (SIGN-23): the wording changed. "Based on N passages from your documents." called official
    # records, public documents and image findings "your documents"; "none of your documents matched" was wrong for a
    # founder with no documents. The cases and their exactness are unchanged.
    def test_the_footer_has_three_cases(self):
        assert _call("basisLine", {"evidence": 3, "unreadable": []}) == "Based on 3 passages, listed below."
        could_not = _call("basisLine", {"evidence": 0, "unreadable": [SCAN]})
        assert "Could not read" in could_not and SCAN in could_not and "general knowledge" not in could_not
        assert _call("basisLine", {"evidence": 0, "unreadable": []}) == \
            "Answered from general knowledge, not from your documents."
        both = _call("basisLine", {"evidence": 1, "unreadable": [SCAN]})
        assert both.startswith("Based on 1 passage, listed below.") and SCAN in both

    def test_an_older_answer_without_the_field_still_reads_as_before(self):
        assert _call("basisLine", {"evidence": 0}) == "Answered from general knowledge, not from your documents."

    def test_no_listed_below_when_no_sources_are_shown(self):
        script = _function_source("basisLine") + (
            "\nprocess.stdout.write(JSON.stringify(basisLine({evidence: 2, unreadable: []}, {listed: false})));")
        result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout) == "Based on 2 passages."

    def test_the_chip_warns_when_a_file_has_no_readable_text(self):
        assert "scanned: SALAAR reads it when you ask" in _call("attachmentMeta", {"status": "ready", "size": 2048, "pages": 2,
                                                             "readablePages": 0})
        partly = _call("attachmentMeta", {"status": "ready", "size": 2048, "pages": 5, "readablePages": 3})
        assert "2 of 5" in partly
        assert _call("attachmentMeta", {"status": "ready", "size": 2048, "pages": 1, "readablePages": 1}) == "2 KB"

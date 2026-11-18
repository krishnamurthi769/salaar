"""DEF-CC-036 part 3.4 v0.2 (owner-approved 2026-11-18, SIGN-19): each attachment says what it adds per answer.

`tokens_per_answer` is the document's share of the MAIN REPLY of each answer that uses it: the excerpts the pipeline's
own retrieval would send (`retrieve_attachment_segments` with `KNOWLEDGE_TOP_K*2` excerpts and its word budget),
formatted by the real `build_context_block`, sized by the script-aware estimator. Nothing is hard-coded, so the cap
tracks the retrieval limits. `tokens_per_answer_capped` says the document is longer than one answer ever carries.
Measured offline (def_cc_036_evidence/measure_after_037.txt): ~1,300 at 2 pages; ~6,500 at most however long.
"""
from __future__ import annotations

import io
import random

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.billing.services import TokenService
from apps.conversations.models import Conversation, ConversationAttachment
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.llm.usage import estimate_tokens
from apps.pipeline.pipeline import ChatPipeline

pytestmark = pytest.mark.django_db

_WORDS = ("rent licence deposit maintenance clause tenant landlord payment month notice period renewal escalation "
          "termination premises society electricity water charges stamp duty registration lock-in agreement party "
          "shall pay amount rupees date annual increase percent security refundable interest default").split()
_HINDI = ["किराया", "अनुबंध", "जमा", "रखरखाव", "भुगतान", "महीना", "नोटिस", "नवीनीकरण", "समझौता", "राशि"]


def _pdf(pages: int, words=_WORDS) -> bytes:
    from reportlab.pdfgen import canvas

    rnd = random.Random(pages)
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for _ in range(pages):
        chosen = [rnd.choice(words) for _ in range(310)]
        y = 800
        for i in range(0, len(chosen), 12):
            c.drawString(40, y, " ".join(chosen[i:i + 12]) + ".")
            y -= 14
        c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture
def api(db):
    user = get_user_model().objects.create_user(email="def-cc-036-34@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(user)
    client = APIClient()
    client.force_authenticate(user=user)
    client.user = user
    return client


def _upload(api, pages=2, *, name="doc.pdf", content=None, content_type="application/pdf"):
    res = api.post("/v1/attachments", {"file": SimpleUploadedFile(name, content or _pdf(pages),
                                                                  content_type=content_type)}, format="multipart")
    assert res.status_code == 201, res.content[:300]
    return res.json()


def test_a_two_page_document_adds_about_1300_tokens(api):
    body = _upload(api, 2)
    assert 1_100 <= body["tokens_per_answer"] <= 1_500, body["tokens_per_answer"]
    assert body["tokens_per_answer_capped"] is False


def test_a_long_document_is_capped_and_says_so(api):
    sixty, hundred = _upload(api, 60), _upload(api, 100)
    assert sixty["tokens_per_answer_capped"] is True and hundred["tokens_per_answer_capped"] is True
    assert 5_500 <= sixty["tokens_per_answer"] <= 7_500, sixty["tokens_per_answer"]
    assert abs(hundred["tokens_per_answer"] - sixty["tokens_per_answer"]) <= 0.05 * sixty["tokens_per_answer"]


def test_the_cap_tracks_the_retrieval_limits(api, monkeypatch):
    """Halve the retrieval word budget and the cap follows: nothing about it is hard-coded."""
    import apps.knowledge.attachment_retrieval as retrieval

    before = _upload(api, 60)["tokens_per_answer"]
    real = retrieval.retrieve_attachment_segments

    def smaller_budget(attachments, query, *, top_k=20, max_words_budget=3500):
        return real(attachments, query, top_k=top_k, max_words_budget=max_words_budget // 2)

    monkeypatch.setattr(retrieval, "retrieve_attachment_segments", smaller_budget)
    after = _upload(api, 60)["tokens_per_answer"]
    assert 0.35 * before <= after <= 0.65 * before, (before, after)


def test_hindi_is_sized_by_its_own_script(api):
    """A Devanagari document is sized at the Devanagari ratio, not by words."""
    # reportlab cannot draw Devanagari, so the Hindi document is a plain-text file
    text = " ".join(random.Random(7).choice(_HINDI) for _ in range(400))
    body = _upload(api, name="notes.txt", content=text.encode("utf-8"), content_type="text/plain")
    words = len(text.split())
    assert body["tokens_per_answer"] >= estimate_tokens(text) * 0.95
    assert body["tokens_per_answer"] > words * 1.2, (body["tokens_per_answer"], words)


def test_an_image_has_no_estimate(api):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (64, 64), "white").save(buf, format="PNG")
    res = api.post("/v1/attachments", {"file": SimpleUploadedFile("pic.png", buf.getvalue(),
                                                                  content_type="image/png")}, format="multipart")
    if res.status_code != 201:
        pytest.skip("images are refused at upload here (BYDESIGN-01)")
    assert res.json()["tokens_per_answer"] is None


class Router(ModelRouter):
    def __init__(self):
        super().__init__(providers={"fake": FakeProvider()})
        self.main_prompt = ""

    def stream(self, messages, **kwargs):
        self.main_prompt = "\n".join(m.text_content for m in messages)
        return super().stream(messages, **kwargs)


def _main_prompt_tokens(user, attachments):
    router = Router()
    conversation = Conversation.objects.create(user=user, title="3.4")
    list(ChatPipeline(router=router, verify_enabled=False, agents_enabled=False).run(
        "Analyse the risks in this lease and tell me what to negotiate before signing", owner=user,
        conversation=conversation, attachments=attachments))
    return estimate_tokens(router.main_prompt)


@pytest.mark.parametrize("pages", [2, 60])
def test_the_number_shown_is_what_the_main_reply_actually_receives(api, pages):
    """The chip is checked against the pipeline: the main reply's input with the document minus without it."""
    body = _upload(api, pages)
    attachment = ConversationAttachment.objects.get(id=body["id"])
    added = _main_prompt_tokens(api.user, [attachment]) - _main_prompt_tokens(api.user, [])
    assert abs(body["tokens_per_answer"] - added) <= 0.15 * added, (body["tokens_per_answer"], added)

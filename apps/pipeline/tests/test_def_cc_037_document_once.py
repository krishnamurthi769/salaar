"""DEF-CC-037 Option A (owner-approved 2026-11-18, SIGN-18): the document's excerpts reach the main reply once.

Before: the retrieved excerpts were written into the system message twice - once as numbered, citable COMPANY CONTEXT
(framed as untrusted data), and again, every segment's text, by `build_multi_document_context` under "HOW TO ANSWER
THIS ONE". Now the directive keeps only its instructions and the file names; `evidence` (citations, the source list,
everything the verification gate reads) is untouched. Offline: the fake model, nothing paid.
"""
from __future__ import annotations

import io
from collections import defaultdict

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

MARKER = "Zebra clause 0371: the licence fee is Rs. 18,000 a month, payable by the 5th."
QUESTION = "What does this lease say about the licence fee and the deposit?"


class Router(ModelRouter):
    def __init__(self):
        super().__init__(providers={"fake": FakeProvider()})
        self.main_prompt = None

    def stream(self, messages, **kwargs):
        self.main_prompt = "\n".join(m.text_content for m in messages)
        return super().stream(messages, **kwargs)


def _lease_pdf() -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    pages = [
        "Leave and licence agreement for Shop No. 14, Gandhi Bazaar, between the Licensor and the Licensee.",
        MARKER,
        "A refundable security deposit of Rs. 1,08,000 is held by the Licensor for the term of the licence.",
        "Society maintenance of Rs. 2,500 a month is paid by the Licensee to the society.",
        "Either party may end this licence with three months' written notice after the lock-in of 11 months.",
    ]
    for text in pages:
        c.drawString(40, 760, text)
        c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture
def user(db):
    u = get_user_model().objects.create_user(email="def-cc-037@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(u)
    return u


def _lease(user):
    api = APIClient()
    api.force_authenticate(user=user)
    res = api.post("/v1/attachments", {"file": SimpleUploadedFile("lease.pdf", _lease_pdf(),
                                                                  content_type="application/pdf")}, format="multipart")
    assert res.status_code == 201, res.content[:300]
    return ConversationAttachment.objects.get(id=res.json()["id"])


def _run(user, attachment, monkeypatch=None, *, verify_spy=None):
    router = Router()
    conversation = Conversation.objects.create(user=user, title="DEF-CC-037")
    pipeline = ChatPipeline(router=router, verify_enabled=verify_spy is not None, agents_enabled=False)
    events = list(pipeline.run(QUESTION, owner=user, conversation=conversation, attachments=[attachment]))
    return router, events


def _old_build_multi_document_context(evidence, query=""):
    """The pre-fix implementation (HEAD 1b206b2), kept here to prove the gate's inputs are identical."""
    if not evidence:
        return ""
    grouped = defaultdict(list)
    for ev in evidence:
        grouped[ev.source].append(ev)
    lines = ["### STRUCTURED EVIDENCE FROM ATTACHED DOCUMENTS:",
             "Founders uploaded the following verified documents. Reason across them with high fidelity.", ""]
    for source_title, items in grouped.items():
        lines.append(f"#### {source_title}")
        for item in items:
            loc_label = f"[{item.title}]" if item.title else ""
            lines.append(f"- {loc_label} {item.text}")
        lines.append("")
    lines.extend(["---", "MULTI-DOCUMENT SYNTHESIS INSTRUCTIONS:",
                  "1. GROUNDING: Attribute facts and numbers directly to the source file and specific location "
                  "(e.g. Page, Sheet, Section).",
                  "2. COMPARISON: If multiple documents present differing assumptions, costs, or projections, "
                  "explicitly highlight differences and contradictions rather than silently harmonizing them.",
                  "3. HONEST ATTRIBUTION: Distinguish between (a) facts explicitly stated in files, (b) calculated "
                  "derivatives, and (c) external industry benchmarks."])
    return "\n".join(lines)


# --------------------------------------------------------------------------- once, not twice
def test_the_documents_excerpts_reach_the_main_reply_once(user):
    router, _events = _run(user, _lease(user))
    assert router.main_prompt is not None, "precondition: the main reply was called"
    assert router.main_prompt.count(MARKER) == 1


def test_the_excerpt_sits_in_company_context_not_in_the_directive(user):
    router, _events = _run(user, _lease(user))
    context, _, directive = router.main_prompt.partition("--- HOW TO ANSWER THIS ONE ---")
    assert MARKER in context.split("--- COMPANY CONTEXT ---", 1)[1]
    assert MARKER not in directive


def test_the_instructions_and_file_names_survive(user):
    router, _events = _run(user, _lease(user))
    directive = router.main_prompt.partition("--- HOW TO ANSWER THIS ONE ---")[2]
    for words in ("MULTI-DOCUMENT SYNTHESIS INSTRUCTIONS", "1. GROUNDING", "2. COMPARISON", "3. HONEST ATTRIBUTION",
                  "Attachment: lease.pdf"):
        assert words in directive, words


# --------------------------------------------------------------------------- the gate is unchanged (rule 12)
def _gate_inputs(user, attachment, monkeypatch, *, old: bool):
    import apps.guardrails.output as output_mod
    import apps.knowledge.attachment_retrieval as retrieval_mod
    from apps.guardrails.output import verify as real_verify

    if old:
        monkeypatch.setattr(retrieval_mod, "build_multi_document_context", _old_build_multi_document_context)
    seen = {}

    def spy(answer, *a, evidence, **k):
        seen["evidence"] = [(e.chunk_id, e.title, e.text) for e in evidence]
        seen["answer"] = answer
        # values compared by content; a stateless helper object (the scope classifier) by its type, not its address
        seen["kwargs"] = {key: (type(value).__name__ if " object at 0x" in repr(value) else repr(value))
                          for key, value in k.items()}
        result = real_verify(answer, *a, evidence=evidence, **k)
        seen["verdict"] = result.as_dict()
        return result

    monkeypatch.setattr(output_mod, "verify", spy)
    router, events = _run(user, attachment, verify_spy=spy)
    citations = [(d.get("title"), d.get("source_ref")) for e, d in events if e == "citation"]
    monkeypatch.undo()
    return seen, citations, router


def test_the_gate_sees_exactly_the_same_evidence_and_citations(user, monkeypatch):
    attachment = _lease(user)
    before, citations_before, _r = _gate_inputs(user, attachment, monkeypatch, old=True)
    after, citations_after, _r = _gate_inputs(user, attachment, monkeypatch, old=False)
    assert before["evidence"], "precondition: the gate was given the document's excerpts"
    assert any(MARKER in text for _id, _title, text in before["evidence"])
    assert after["evidence"] == before["evidence"]
    assert after["kwargs"] == before["kwargs"]          # every other gate input (support evidence, figures, ...)
    assert after["answer"] == before["answer"]          # the offline model answers alike, so ...
    assert after["verdict"] == before["verdict"]        # ... the gate's verdict is identical too
    assert citations_after == citations_before and citations_after


# --------------------------------------------------------------------------- size
def test_the_main_reply_shrinks_by_the_excerpts_size(user, monkeypatch):
    attachment = _lease(user)
    _b, _c, before = _gate_inputs(user, attachment, monkeypatch, old=True)
    _a, _c2, after = _gate_inputs(user, attachment, monkeypatch, old=False)
    saved = estimate_tokens(before.main_prompt) - estimate_tokens(after.main_prompt)
    excerpts = estimate_tokens("\n".join(text for _id, _t, text in _b["evidence"] if "lease.pdf" in _t))
    assert saved > 0
    assert abs(saved - excerpts) <= max(20, excerpts * 0.25), (saved, excerpts)

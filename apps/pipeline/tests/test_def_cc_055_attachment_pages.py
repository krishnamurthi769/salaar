"""DEF-CC-055 (SIGN-42, CC_ATTACHMENT_APPLICABILITY_SPEC.md F1): SALAAR never discards pages of the founder's own file.

A 3-page lease was attached and asked about. The evidence applicability engine - keyword rules meant for the knowledge
library - judged the question's business "general_business" with no place, and dropped page 1 ("Local Hyderabad
market/municipal metric is inapplicable to target location") and page 3 ("FSSAI food regulatory record is
inapplicable to non-food sector"). The answer then said the lease "says nothing about deposits or licences", released
as verified (measured on cd1b6f7 with the real model, demo trials under SIGN-41).

Now the engine judges the library only; the founder's attachments reach the model whole. Fake provider and fake
embedder only: no paid calls.
"""
import io

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.billing.services import TokenService
from apps.conversations.models import ConversationAttachment
from apps.knowledge.retrieval import Evidence
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline.business_context import extract_business_context
from apps.pipeline.pipeline import ChatPipeline, judge_applicability

# One distinctive phrase per page; pages 1 and 3 carry the words the engine's rules react to.
PAGES = [
    ["SAMPLE LEASE page one.", "Monthly rent is Rs 48,000 for the Hyderabad commercial lease.",
     "Security deposit: six months of rent, refundable within 30 days. Marker PAGE-ONE-DEPOSIT."],
    ["SAMPLE LEASE page two.", "Both parties are locked in for the first eight months.",
     "After that, three months of written notice. Marker PAGE-TWO-LOCKIN."],
    ["SAMPLE LEASE page three.", "The tenant obtains the FSSAI licence, the GHMC trade licence and the fire NOC.",
     "The kitchen exhaust needs written approval. Marker PAGE-THREE-LICENCES."],
]
MARKERS = ["PAGE-ONE-DEPOSIT", "PAGE-TWO-LOCKIN", "PAGE-THREE-LICENCES"]
NAME = "sample_lease.pdf"


def _lease_pdf() -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for lines in PAGES:
        y = 750
        for line in lines:
            c.drawString(72, y, line)
            y -= 24
        c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture
def user(db):
    u = get_user_model().objects.create_user(email="def-cc-055@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(u)
    return u


@pytest.fixture
def lease(user):
    api = APIClient()
    api.force_authenticate(user=user)
    res = api.post("/v1/attachments", {"file": SimpleUploadedFile(NAME, _lease_pdf(), content_type="application/pdf")},
                   format="multipart")
    assert res.status_code == 201, res.content
    att = ConversationAttachment.objects.get(id=res.json()["id"])
    assert len(att.segments) == 3, "precondition: one passage per page"
    return att


class PromptRouter(ModelRouter):
    """The fake provider, with every prompt kept."""

    def __init__(self):
        super().__init__(providers={"fake": FakeProvider()})
        self.prompts: list[str] = []

    def complete(self, messages, **kwargs):
        self.prompts.append("\n".join(m.text_content for m in messages))
        return super().complete(messages, **kwargs)

    def stream(self, messages, **kwargs):
        self.prompts.append("\n".join(m.text_content for m in messages))
        return super().stream(messages, **kwargs)


@pytest.mark.parametrize("question", [
    "Summarise this document",
    "What does this lease say about the lock-in, the deposit and the licences I need before I open?",
    "I want to open a bakery in Pune with 5 lakh. Is this lease good for me?",
])
def test_every_page_of_the_founders_file_reaches_the_model(user, lease, question):
    router = PromptRouter()
    events = list(ChatPipeline(router=router, verify_enabled=True).run(question, owner=user, attachments=[lease]))
    composer = router.prompts[-1]
    missing = [m for m in MARKERS if m not in composer]
    assert not missing, f"pages missing from the model's input: {missing}"
    excluded = [d for e, d in events if e == "verification" and d.get("stage") == "evidence_applicability"]
    named = [t for d in excluded for t in d.get("rejected_titles", []) if NAME in t]
    assert not named, f"the founder's file was reported as excluded: {named}"


def _library(text, title="Hyderabad cloud kitchen benchmarks"):
    return Evidence(chunk_id="lib-1", document_id="lib-doc", title=title, source=title, source_ref=title,
                    source_date=None, score=0.9, text=text)


def _attached(text):
    return Evidence(chunk_id="att-x-seg-0", document_id="att-x", title=f"{NAME} · page 1",
                    source=f"Attachment: {NAME}", source_ref=f"{NAME} · page 1", source_date=None, score=1.0,
                    text=text, attachment_id="att-x")


HYDERABAD_RENT = "Commercial lease rent in Hyderabad is Rs 60,000 a month for 600 sq ft near the market."


def test_the_library_is_still_filtered_and_the_attachment_is_not():
    context = extract_business_context("I want to open a bakery in Pune with 5 lakh", budget=500000)
    library, attached = _library(HYDERABAD_RENT), _attached(HYDERABAD_RENT)
    assessment, kept = judge_applicability([library, attached], context)
    assert library not in kept, "the library filter no longer drops another city's rent"
    assert [ev for ev, _ in assessment.rejected_evidence] == [library]
    assert attached in kept and kept[-1] is attached, "the founder's page was judged or moved"


def test_with_only_attachments_nothing_is_judged():
    context = extract_business_context("Summarise this document")
    attached = [_attached(HYDERABAD_RENT), _attached("The tenant obtains the FSSAI licence.")]
    assessment, kept = judge_applicability(attached, context)
    assert assessment is None and kept == attached


def test_the_critic_cannot_name_an_attachment_as_rejected():
    from apps.guardrails.critic import CriticAgent

    context = extract_business_context("Summarise this document")
    assessment, _ = judge_applicability([_library("Cloud kitchen rent in Hyderabad is Rs 60,000 a month."),
                                         _attached(HYDERABAD_RENT)], context)
    answer = f"Per {NAME} · page 1, the rent is Rs 60,000 a month."
    verdict = CriticAgent.evaluate(answer, context=context, applicability=assessment, total_budget=None,
                                   authoritative_plan=None, deliverables=[], goal="Summarise this document")
    assert not [f for f in verdict.findings if f.issue == "Rejected Evidence Cited as Grounding"], verdict.findings

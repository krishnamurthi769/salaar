"""DEF-CC-023 (G2 step 5): the constructed case the report leads with (G2_HUNK_PLAN.md §10.2; SIGN-05).

A currently-checked sentence that restates a founder figure against evidence that omits it is marked unsupported:
Allowances A and C (DEF-CC-022) cover only sentences newly checked by Rules 1-2. This pins the exposure, through
verify() with given_figures and once end to end through the pipeline with real uploaded attachments (segment
retrieval; no embeddings). Fake LLM only; no paid calls. It proves the mechanism, not how often it happens.

Case C is a KNOWN DEFECT pinned, not the design: the plan expected it supported, because the document states
the founder's ₹5,00,000. It is unsupported today: verify()'s support test compares raw numbers ({5, 100000}
against {500000}), while figures() reads both as 500000. That is DEF-CC-029; when it is fixed, C flips to
supported and this expectation must change with it.
"""
import io

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.guardrails.figures import figures
from apps.guardrails.output import verify
from apps.knowledge.retrieval import Evidence

QUESTION = "My budget is ₹5 lakh. Here are my documents; does the plan fit?"
CASES = {
    "A": ("Lease. Monthly rent is ₹18,000 per month for the ground-floor unit.",
          "Your budget is ₹5 lakh, so the ₹18,000 rent fits."),
    "B": ("Quotation. Kitchen equipment total is ₹1,90,000 including installation.",
          "Your budget is ₹5 lakh, and the equipment quote is ₹1,90,000."),
    "C": ("Founder plan. Total budget is ₹5,00,000 for the first 90 days.",
          "Your budget is ₹5 lakh."),
}


def _ev(text):
    return Evidence(chunk_id="c", document_id="d", title="doc.pdf", source="doc.pdf", source_ref="doc.pdf",
                    source_date=None, score=1.0, text=text)


@pytest.mark.parametrize("case, expect_unsupported", [("A", True), ("B", True), ("C", True)])  # C: DEF-CC-029
def test_constructed_case_through_verify(case, expect_unsupported):
    source, sentence = CASES[case]
    v = verify(sentence, evidence=[_ev(source)], given_figures=figures(QUESTION), emit_counters=False)
    assert v.checked == 1
    assert (v.unsupported == [sentence]) is expect_unsupported, (case, v.unsupported)


def _pdf(text: str) -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 750, text)
    c.showPage()
    c.save()
    return buf.getvalue()


@pytest.mark.django_db
@pytest.mark.parametrize("case, expect_unsupported", [("A", True), ("B", True), ("C", True)])  # C: DEF-CC-029
def test_constructed_case_end_to_end_with_an_uploaded_attachment(case, expect_unsupported):
    from apps.billing.services import TokenService
    from apps.conversations.models import ConversationAttachment
    from apps.llm.providers.fake import FakeProvider
    from apps.llm.router import ModelRouter
    from apps.pipeline.pipeline import ChatPipeline
    user = get_user_model().objects.create_user(email=f"def-cc-023-{case}@example.com", password="x")
    TokenService.ensure_signup_grant(user)
    api = APIClient()
    api.force_authenticate(user=user)
    source, sentence = CASES[case]
    res = api.post("/v1/attachments", {"file": SimpleUploadedFile(f"case_{case}.pdf", _pdf(source))},
                   format="multipart")
    assert res.status_code == 201, res.content
    att = ConversationAttachment.objects.get(id=res.json()["id"])
    pipeline = ChatPipeline(router=ModelRouter(providers={"fake": FakeProvider(reply=sentence)}), verify_enabled=True)
    events = list(pipeline.run(QUESTION, owner=user, attachments=[att]))
    stage = [d for e, d in events if e == "verification" and d.get("stage") == "answer"][-1]
    assert (stage["unsupported"] == [sentence]) is expect_unsupported, (case, stage)

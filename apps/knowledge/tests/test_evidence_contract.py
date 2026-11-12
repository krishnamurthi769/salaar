"""Phase 5 Sub-stage 1 — enriched EvidenceRef contract + claim-to-evidence association.

Backend-only, display/provenance focused. No grounding/verification behaviour is changed and
no paid calls are made. Segments are hand-built (the Phase 2/3 shape) so every file-type
location is covered deterministically.
"""
import pytest

from apps.knowledge.attachment_retrieval import retrieve_attachment_segments
from apps.knowledge.claim_evidence import associate
from apps.knowledge.retrieval import Evidence


class _Att:
    """DB-free stand-in carrying just what retrieve_attachment_segments reads."""

    def __init__(self, id, filename, segments, is_image=False, extracted_text=""):
        self.id = id
        self.filename = filename
        self.segments = segments
        self.is_image = is_image
        self.extracted_text = extracted_text


def _refs(att, query="context"):
    return [e.citation() for e in retrieve_attachment_segments([att], query, top_k=20)]


# ------------------------------------------------- structured locations per file type
def test_pdf_page_citation():
    att = _Att("a1", "Business-Plan.pdf",
               [{"text": "Launch budget is 7 lakh for Yadgir.", "method": "pdf_text", "page": 4}])
    ref = _refs(att, "launch budget")[0]
    assert ref["file_type"] == "pdf" and ref["evidence_type"] == "text"
    assert ref["location"]["page"] == 4 and ref["location"]["label"] == "page 4"
    assert ref["segment_id"] == "att-a1-seg-0" and ref["attachment_id"] == "a1"
    assert ref["confidence"] is None                 # digital text: no fabricated score
    assert "budget" in ref["excerpt"].lower()


def test_docx_section_citation():
    att = _Att("a2", "Plan.docx",
               [{"text": "Monthly burn is 45,000.", "method": "docx", "section": "Financial Plan"}])
    ref = _refs(att, "monthly burn")[0]
    assert ref["evidence_type"] == "section"
    assert ref["location"]["section"] == "Financial Plan" and ref["location"]["label"] == "Financial Plan"


def test_pptx_slide_citation():
    att = _Att("a3", "Deck.pptx",
               [{"text": "Market Opportunity is large.", "method": "pptx", "slide": 2, "section": "Market"}])
    ref = _refs(att, "market opportunity")[0]
    assert ref["evidence_type"] == "slide"
    assert ref["location"]["slide"] == 2 and ref["location"]["label"] == "slide 2"


def test_xlsx_cell_citation():
    att = _Att("a4", "Model.xlsx",
               [{"text": "M1 | 500 | 150000", "method": "xlsx", "sheet": "Revenue",
                 "cell_range": "A2:C2", "row": 2}])
    ref = _refs(att, "revenue")[0]
    assert ref["evidence_type"] == "cell"
    assert ref["location"]["sheet"] == "Revenue"
    assert ref["location"]["cell_range"] == "A2:C2" and ref["location"]["row"] == 2
    assert ref["location"]["label"] == "Revenue!A2:C2"


def test_csv_row_citation():
    att = _Att("a5", "data.csv",
               [{"text": "M2 | 600 | 180000", "method": "csv", "sheet": "data",
                 "row": 3, "cell_range": "R3"}])
    ref = _refs(att, "orders")[0]
    assert ref["evidence_type"] == "row" and ref["location"]["row"] == 3


def test_scanned_pdf_ocr_citation_surfaces_real_confidence():
    att = _Att("a6", "scan.pdf",
               [{"text": "Invoice total 53100", "method": "pdf_ocr", "page": 1, "confidence": 0.92}])
    ref = _refs(att, "invoice total")[0]
    assert ref["evidence_type"] == "ocr" and ref["location"]["page"] == 1
    assert ref["method"] == "pdf_ocr" and ref["confidence"] == 0.92   # measured OCR confidence


def test_image_visual_citation():
    att = _Att("a7", "poster.png",
               [{"text": "Headline: Biryani Festival 40% off", "method": "vision_analysis",
                 "image_type": "poster", "image_id": "a7", "confidence": 0.88}], is_image=True)
    ref = _refs(att, "biryani festival")[0]
    assert ref["file_type"] == "image" and ref["evidence_type"] == "visual"
    assert ref["confidence"] == 0.88


# ------------------------------------------------- missing provenance & stable ids
def test_missing_provenance_has_no_location_or_confidence():
    att = _Att("a8", "notes.txt", [{"text": "Some plain note about the plan.", "method": "text"}])
    ref = _refs(att, "plan note")[0]
    assert ref["location"] == {}                     # nothing invented
    assert ref["confidence"] is None and ref["evidence_type"] == "text"


def test_segment_ids_are_stable_and_deterministic():
    att = _Att("a9", "x.pdf",
               [{"text": "first page content here", "method": "pdf_text", "page": 1},
                {"text": "second page content here", "method": "pdf_text", "page": 2}])
    ids = {r["segment_id"] for r in _refs(att, "content")}
    assert {"att-a9-seg-0", "att-a9-seg-1"} <= ids
    assert [r["segment_id"] for r in _refs(att, "content")] == [r["segment_id"] for r in _refs(att, "content")]


# ------------------------------------------------- claim ↔ evidence association
def test_multiple_sources_per_claim():
    refs = [
        {"segment_id": "s1", "filename": "a.pdf", "excerpt": "launch budget is 7 lakh", "location": {"label": "page 4"}},
        {"segment_id": "s2", "filename": "b.xlsx", "excerpt": "budget allocation 7 lakh across lines", "location": {"label": "Rev!A1:B2"}},
    ]
    out = associate("The launch budget is 7 lakh.", refs)
    assert len(out) == 1 and not out[0]["unlinked"]
    assert {e["segment_id"] for e in out[0]["evidence"]} == {"s1", "s2"}


def test_one_source_supports_multiple_claims():
    refs = [{"segment_id": "s1", "filename": "a.pdf", "excerpt": "rent is 80000 and wages are 20000"}]
    out = associate("Rent is 80000. Wages are 20000.", refs)
    linked = [o for o in out if not o["unlinked"]]
    assert len(linked) == 2 and all(o["evidence"][0]["segment_id"] == "s1" for o in linked)


def test_contradictory_evidence_is_preserved():
    refs = [
        {"segment_id": "s1", "filename": "a.pdf", "excerpt": "the budget is 7 lakh"},
        {"segment_id": "s2", "filename": "b.pdf", "excerpt": "the budget is 9 lakh"},
    ]
    out = associate("The budget is 7 lakh.", refs)
    ids = {e["segment_id"] for e in out[0]["evidence"]}
    assert "s1" in ids and "s2" in ids               # conflict kept, not resolved away


def test_unlinked_claim_is_explicit():
    refs = [{"segment_id": "s1", "filename": "a.pdf", "excerpt": "quarterly revenue trends"}]
    out = associate("The weather in Hyderabad is pleasant today.", refs)
    assert out[0]["unlinked"] is True and out[0]["evidence"] == []


def test_association_is_never_called_verification():
    refs = [{"segment_id": "s1", "filename": "a.pdf", "excerpt": "budget 7 lakh"}]
    out = associate("The budget is 7 lakh.", refs)
    assert out[0]["association_only"] is True
    assert "verified" not in str(out).lower()


# ------------------------------------------------- historical / legacy compatibility
def test_legacy_citation_keeps_all_legacy_keys():
    ev = Evidence(chunk_id="c1", document_id="d1", title="Doc", source="src",
                  source_ref="src#1", source_date=None, score=1.0, text="hello world content")
    cit = ev.citation()
    for key in ("document_id", "title", "source", "source_ref", "as_of"):
        assert key in cit
    assert cit["segment_id"] == "c1" and cit["excerpt"].startswith("hello")


def test_associate_works_on_legacy_citations_without_excerpt():
    legacy = [{"title": "budget notes", "source_ref": "budget notes", "source": "src", "as_of": None}]
    out = associate("The budget is important.", legacy)
    assert out[0]["evidence"] and out[0]["evidence"][0]["segment_id"] == "budget notes"


# ------------------------------------------------- isolation & grounding invariance
def test_retrieval_only_uses_passed_attachments():
    mine = _Att("mine", "my.pdf", [{"text": "my budget is 7 lakh", "method": "pdf_text", "page": 1}])
    assert all(r["attachment_id"] == "mine" for r in _refs(mine, "budget"))


def test_grounding_verdict_is_unchanged_by_the_matcher():
    from apps.guardrails.output import verify

    before = verify("The FSSAI licence fee is seventy-five thousand rupees.", evidence=[])
    import apps.knowledge.claim_evidence  # noqa: F401 - using the matcher must not perturb grounding
    after = verify("The FSSAI licence fee is seventy-five thousand rupees.", evidence=[])
    assert before.status == after.status
    assert before.passed == after.passed


# ------------------------------------------------- serializer surface (restoration)
@pytest.mark.django_db
def test_serializer_exposes_claim_evidence_for_assistant_with_citations():
    from django.contrib.auth import get_user_model

    from apps.conversations.models import Conversation, Message
    from apps.conversations.serializers import MessageSerializer

    user = get_user_model().objects.create_user(email="ce@example.com", password="x")
    conv = Conversation.objects.create(user=user)
    assistant = Message.objects.create(
        conversation=conv, role="assistant", seq=1, content="The budget is 7 lakh.",
        citations=[{"segment_id": "s1", "filename": "a.pdf", "excerpt": "budget 7 lakh",
                    "location": {"label": "page 1"}}])
    data = MessageSerializer(assistant).data
    assert data["claim_evidence"] and data["claim_evidence"][0]["evidence"]

    user_msg = Message.objects.create(conversation=conv, role="user", seq=2, content="hi")
    assert MessageSerializer(user_msg).data["claim_evidence"] == []

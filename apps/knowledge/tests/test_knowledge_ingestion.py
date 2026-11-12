"""Unified Knowledge Stage B — consent-aware ingestion, dedup, provenance, deletion, isolation.

All synthetic; uses the configured (fake) embedder. No paid calls. Grounding/critic/pipeline
are never imported or touched here.
"""
import pytest
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile

from apps.conversations.models import ConversationAttachment
from apps.knowledge.knowledge_ingestion import (
    delete_knowledge_document,
    ingest_attachment_to_knowledge,
)
from apps.knowledge.models import Chunk, Document
from apps.knowledge.retrieval import retrieve
from apps.organisations.models import default_organization_for

CONV_ONLY = Document.IngestionMode.CONVERSATION_ONLY
KB = Document.IngestionMode.KNOWLEDGE_BASE
BOTH = Document.IngestionMode.CONVERSATION_AND_KNOWLEDGE_BASE


@pytest.fixture
def user(db):
    u = get_user_model().objects.create_user(email="kb@example.com", password="x")
    return u


def _attach(user, filename="Business-Plan.pdf", segments=None, text="", is_image=False, org=None):
    org = org or default_organization_for(user)
    content_type = "image/png" if is_image else "application/pdf"
    att = ConversationAttachment(
        user=user, organization=org, filename=filename, content_type=content_type,
        file_size=64, is_image=is_image, segments=segments or [], extracted_text=text)
    att.file.save(filename, ContentFile(b"original-bytes"), save=True)
    return att


_PDF_SEGS = [
    {"text": "The launch budget for the Yadgir cloud kitchen pilot is 7 lakh rupees.",
     "method": "pdf_text", "page": 4},
    {"text": "Monthly fixed burn is budgeted at 45,000 across rent and salaries.",
     "method": "pdf_text", "page": 5},
]


# --------------------------------------------------------------- consent modes
@pytest.mark.django_db
def test_conversation_only_persists_nothing(user):
    att = _attach(user, segments=_PDF_SEGS, text="x")
    result = ingest_attachment_to_knowledge(att, mode=CONV_ONLY)
    assert result.persisted is False and result.document is None
    assert Document.objects.count() == 0


@pytest.mark.django_db
def test_knowledge_base_persists_and_indexes_with_provenance(user):
    att = _attach(user, segments=_PDF_SEGS, text="x")
    result = ingest_attachment_to_knowledge(att, mode=KB, collection="finance")
    doc = result.document
    assert result.persisted and doc.status == Document.Status.INDEXED
    assert doc.ingestion_mode == KB and doc.collection == "finance"
    assert doc.source_attachment_id == att.id and doc.visibility == Document.Visibility.PRIVATE
    chunks = list(doc.chunks.all())
    assert chunks, "expected indexed chunks"
    page4 = next(c for c in chunks if "Yadgir" in c.text)
    assert page4.provenance.get("page") == 4 and page4.provenance.get("label") == "page 4"
    assert page4.provenance.get("confidence") is None   # digital text: no fabricated score


@pytest.mark.django_db
def test_both_mode_also_persists(user):
    att = _attach(user, segments=_PDF_SEGS, text="x")
    assert ingest_attachment_to_knowledge(att, mode=BOTH).document.status == Document.Status.INDEXED


# --------------------------------------------------------------- dedup
@pytest.mark.django_db
def test_duplicate_content_is_reused_not_reindexed(user):
    a1 = _attach(user, segments=_PDF_SEGS, text="x")
    first = ingest_attachment_to_knowledge(a1, mode=KB).document
    a2 = _attach(user, filename="copy.pdf", segments=_PDF_SEGS, text="x")  # identical content
    second = ingest_attachment_to_knowledge(a2, mode=KB)
    assert second.duplicate is True and second.document.id == first.id
    assert Document.objects.filter(status=Document.Status.INDEXED).count() == 1


# --------------------------------------------------------------- persistent RAG + isolation
@pytest.mark.django_db
def test_saved_document_is_retrievable_by_owner(user):
    att = _attach(user, segments=_PDF_SEGS, text="x")
    ingest_attachment_to_knowledge(att, mode=KB)
    result = retrieve(query="launch budget Yadgir cloud kitchen", owner=user)
    assert result.evidence, "owner should retrieve their saved knowledge"
    assert any("Yadgir" in ev.text or "budget" in ev.text.lower() for ev in result.evidence)


@pytest.mark.django_db
def test_another_user_cannot_retrieve_private_knowledge(user):
    att = _attach(user, segments=_PDF_SEGS, text="x")
    doc = ingest_attachment_to_knowledge(att, mode=KB).document
    other = get_user_model().objects.create_user(email="other@example.com", password="x")
    result = retrieve(query="launch budget Yadgir cloud kitchen", owner=other)
    assert all(ev.document_id != str(doc.id) for ev in result.evidence)


# --------------------------------------------------------------- deletion lifecycle
@pytest.mark.django_db
def test_deletion_purges_chunks_and_stops_retrieval(user):
    att = _attach(user, segments=_PDF_SEGS, text="x")
    doc = ingest_attachment_to_knowledge(att, mode=KB).document
    assert doc.chunks.exists()

    delete_knowledge_document(doc.id, user=user)
    doc.refresh_from_db()
    assert doc.status == Document.Status.DELETED
    assert not Chunk.objects.filter(document=doc).exists()
    result = retrieve(query="launch budget Yadgir cloud kitchen", owner=user)
    assert all(ev.document_id != str(doc.id) for ev in result.evidence)


@pytest.mark.django_db
def test_delete_requires_ownership(user):
    att = _attach(user, segments=_PDF_SEGS, text="x")
    doc = ingest_attachment_to_knowledge(att, mode=KB).document
    other = get_user_model().objects.create_user(email="intruder@example.com", password="x")
    with pytest.raises(PermissionError):
        delete_knowledge_document(doc.id, user=other)
    assert Chunk.objects.filter(document=doc).exists()   # untouched


@pytest.mark.django_db
def test_reupload_allowed_after_deletion(user):
    a1 = _attach(user, segments=_PDF_SEGS, text="x")
    doc1 = ingest_attachment_to_knowledge(a1, mode=KB).document
    delete_knowledge_document(doc1.id, user=user)
    a2 = _attach(user, filename="again.pdf", segments=_PDF_SEGS, text="x")
    second = ingest_attachment_to_knowledge(a2, mode=KB)
    assert second.duplicate is False and second.document.status == Document.Status.INDEXED


# --------------------------------------------------------------- failure honesty
@pytest.mark.django_db
def test_empty_attachment_is_not_persisted(user):
    att = _attach(user, segments=[], text="")
    result = ingest_attachment_to_knowledge(att, mode=KB)
    assert result.persisted is False and Document.objects.count() == 0


@pytest.mark.django_db
def test_plain_text_attachment_without_segments_still_indexes(user):
    att = _attach(user, filename="note.txt",
                  text="Our pricing strategy targets a 35 percent gross margin for the pilot.")
    doc = ingest_attachment_to_knowledge(att, mode=KB).document
    assert doc.status == Document.Status.INDEXED and doc.chunks.exists()
    assert doc.chunks.first().provenance == {}      # no segments → no invented provenance


# --------------------------------------------------------------- correction A: cross-user isolation
@pytest.mark.django_db
def test_identical_content_two_users_same_org_stay_separate_and_isolated():
    from apps.organisations.models import Membership, Organization

    org = Organization.objects.create(name="Shared Co")
    UserModel = get_user_model()
    a = UserModel.objects.create_user(email="a@shared.co", password="x")
    b = UserModel.objects.create_user(email="b@shared.co", password="x")
    Membership.objects.create(organization=org, user=a, role=Organization.Role.MEMBER)
    Membership.objects.create(organization=org, user=b, role=Organization.Role.MEMBER)

    att_a = _attach(a, filename="plan.pdf", segments=_PDF_SEGS, text="x", org=org)
    att_b = _attach(b, filename="plan.pdf", segments=_PDF_SEGS, text="x", org=org)   # identical content
    doc_a = ingest_attachment_to_knowledge(att_a, mode=KB).document
    result_b = ingest_attachment_to_knowledge(att_b, mode=KB)
    doc_b = result_b.document

    # Owner-scoped dedup: B gets its OWN private record, never A's.
    assert result_b.duplicate is False
    assert doc_b.id != doc_a.id
    assert doc_a.owner_id == a.id and doc_b.owner_id == b.id
    assert Document.objects.filter(status=Document.Status.INDEXED).count() == 2

    # And B cannot retrieve A's private document (nor vice versa).
    res_b = retrieve(query="launch budget Yadgir cloud kitchen", owner=b)
    assert all(ev.document_id != str(doc_a.id) for ev in res_b.evidence)
    res_a = retrieve(query="launch budget Yadgir cloud kitchen", owner=a)
    assert all(ev.document_id != str(doc_b.id) for ev in res_a.evidence)


# --------------------------------------------------------------- correction B: attachment multiplicity
@pytest.mark.django_db
def test_multiple_attachments_for_one_document_are_all_recorded(user):
    a1 = _attach(user, filename="plan.pdf", segments=_PDF_SEGS, text="x")
    doc = ingest_attachment_to_knowledge(a1, mode=KB).document
    a2 = _attach(user, filename="plan-again.pdf", segments=_PDF_SEGS, text="x")   # same content, same owner
    second = ingest_attachment_to_knowledge(a2, mode=KB)
    assert second.duplicate is True and second.document.id == doc.id
    # Both promoting attachments are preserved (single FK would have lost a2).
    recorded = set(doc.source_attachments.values_list("id", flat=True))
    assert {a1.id, a2.id} <= recorded


# --------------------------------------------------------------- safeguard 2: image/vision not indexed
@pytest.mark.django_db
def test_image_attachment_is_not_indexed_as_knowledge(user):
    poster = _attach(user, filename="poster.png", is_image=True,
                     segments=[{"text": "[SIMULATED] Biryani Festival 40% off", "method": "vision_analysis",
                                "image_type": "poster", "confidence": 0.88}])
    result = ingest_attachment_to_knowledge(poster, mode=KB)
    assert result.persisted is False and result.document is None
    assert Document.objects.count() == 0
    assert "vision qualification" in result.reason.lower()


@pytest.mark.django_db
def test_scanned_ocr_only_attachment_is_not_indexed(user):
    scan = _attach(user, filename="scan.pdf",
                   segments=[{"text": "Invoice total 53100", "method": "pdf_ocr", "page": 1, "confidence": 0.9}])
    result = ingest_attachment_to_knowledge(scan, mode=KB)
    assert result.persisted is False and Document.objects.count() == 0

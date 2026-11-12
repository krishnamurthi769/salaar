"""Unified Knowledge Stage B Remediation Tests:
- A. Owner-scoped deduplication
- B. Multiple attachment provenance (source_attachments M2M)
- C. Refuse unqualified image-to-KB ingestion & safe partial processing
- D. Document Tab privacy correction (same-organization isolation)
"""
import pytest
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from rest_framework import status
from rest_framework.test import APIClient

from apps.conversations.models import ConversationAttachment
from apps.knowledge.knowledge_ingestion import (
    delete_knowledge_document,
    ingest_attachment_to_knowledge,
)
from apps.knowledge.models import Chunk, Document
from apps.organisations.models import Membership, Organization, default_organization_for

User = get_user_model()

KB = Document.IngestionMode.KNOWLEDGE_BASE
CONV_ONLY = Document.IngestionMode.CONVERSATION_ONLY

_DIGITAL_SEGS = [
    {"text": "Hyderabad cloud kitchen operational guidelines for 2026.",
     "method": "pdf_text", "page": 1},
    {"text": "Monthly pilot budget is 5 lakh rupees with 35% margin target.",
     "method": "pdf_text", "page": 2},
]

_OCR_SEGS = [
    {"text": "[Scanned Text from Image]", "method": "pdf_ocr", "page": 1, "confidence": 0.85},
    {"text": "", "method": "pdf_ocr_needed", "page": 2, "confidence": 0.0, "needs_ocr": True},
]

_MIXED_SEGS = [
    {"text": "Digital Section: Hyderabad cloud kitchen market analysis.",
     "method": "pdf_text", "page": 1},
    {"text": "Unverified OCR Scan: handwritten receipt note.",
     "method": "pdf_ocr", "page": 2, "confidence": 0.6},
]


def _make_attachment(user, org=None, filename="doc.pdf", segments=None, text="", is_image=False, content_type="application/pdf"):
    if org is None:
        org = default_organization_for(user)
    att = ConversationAttachment(
        user=user,
        organization=org,
        filename=filename,
        content_type=content_type,
        file_size=128,
        is_image=is_image,
        segments=segments or [],
        extracted_text=text,
    )
    att.file.save(filename, ContentFile(b"binary-content-bytes"), save=True)
    return att


# ==============================================================================
# A. Owner-scoped deduplication
# ==============================================================================
@pytest.mark.django_db
class TestOwnerScopedDeduplication:

    def test_same_user_same_org_same_content_reuses_document(self):
        user = User.objects.create_user(email="founder1@example.com", password="x")
        org = default_organization_for(user)

        a1 = _make_attachment(user, org=org, filename="plan_v1.pdf", segments=_DIGITAL_SEGS)
        res1 = ingest_attachment_to_knowledge(a1, mode=KB)
        assert res1.persisted is True and res1.duplicate is False
        doc1 = res1.document

        a2 = _make_attachment(user, org=org, filename="plan_v1_copy.pdf", segments=_DIGITAL_SEGS)
        res2 = ingest_attachment_to_knowledge(a2, mode=KB)
        assert res2.persisted is True and res2.duplicate is True
        assert res2.document.id == doc1.id
        assert Document.objects.filter(owner=user, status=Document.Status.INDEXED).count() == 1

    def test_different_users_same_org_same_content_creates_separate_private_documents(self):
        company = Organization.objects.create(name="Shared Company Pvt Ltd")
        user_a = User.objects.create_user(email="alice@company.com", password="x")
        user_b = User.objects.create_user(email="bob@company.com", password="x")
        Membership.objects.create(organization=company, user=user_a, role=Organization.Role.ADMIN)
        Membership.objects.create(organization=company, user=user_b, role=Organization.Role.MEMBER)

        # Alice uploads and promotes
        att_a = _make_attachment(user_a, org=company, filename="strategy.pdf", segments=_DIGITAL_SEGS)
        res_a = ingest_attachment_to_knowledge(att_a, mode=KB)
        assert res_a.persisted is True
        doc_a = res_a.document
        assert doc_a.owner == user_a
        assert doc_a.visibility == Document.Visibility.PRIVATE

        # Bob uploads identical content in the same company
        att_b = _make_attachment(user_b, org=company, filename="strategy.pdf", segments=_DIGITAL_SEGS)
        res_b = ingest_attachment_to_knowledge(att_b, mode=KB)
        assert res_b.persisted is True
        doc_b = res_b.document
        assert doc_b.owner == user_b
        assert doc_b.visibility == Document.Visibility.PRIVATE

        # Must NOT deduplicate across users — Bob receives his own document!
        assert doc_b.id != doc_a.id
        assert res_b.duplicate is False
        assert Document.objects.filter(organization=company, status=Document.Status.INDEXED).count() == 2

    def test_different_users_different_orgs_same_content_creates_separate_documents(self):
        user1 = User.objects.create_user(email="user1@startup1.com", password="x")
        user2 = User.objects.create_user(email="user2@startup2.com", password="x")

        att1 = _make_attachment(user1, filename="file.pdf", segments=_DIGITAL_SEGS)
        res1 = ingest_attachment_to_knowledge(att1, mode=KB)

        att2 = _make_attachment(user2, filename="file.pdf", segments=_DIGITAL_SEGS)
        res2 = ingest_attachment_to_knowledge(att2, mode=KB)

        assert res1.document.id != res2.document.id
        assert res2.duplicate is False

    def test_deleted_document_reupload_allowed_and_creates_new_document(self):
        user = User.objects.create_user(email="deluser@example.com", password="x")
        att1 = _make_attachment(user, segments=_DIGITAL_SEGS)
        res1 = ingest_attachment_to_knowledge(att1, mode=KB)
        doc1 = res1.document
        assert doc1.status == Document.Status.INDEXED

        delete_knowledge_document(doc1.id, user=user)
        doc1.refresh_from_db()
        assert doc1.status == Document.Status.DELETED

        att2 = _make_attachment(user, filename="reuploaded.pdf", segments=_DIGITAL_SEGS)
        res2 = ingest_attachment_to_knowledge(att2, mode=KB)
        assert res2.duplicate is False
        assert res2.document.id != doc1.id
        assert res2.document.status == Document.Status.INDEXED


# ==============================================================================
# B. Multiple attachment provenance (source_attachments M2M)
# ==============================================================================
@pytest.mark.django_db
class TestMultipleAttachmentProvenance:

    def test_first_and_second_attachments_linked_to_m2m(self):
        user = User.objects.create_user(email="m2m_founder@example.com", password="x")
        att1 = _make_attachment(user, filename="version1.pdf", segments=_DIGITAL_SEGS)
        res1 = ingest_attachment_to_knowledge(att1, mode=KB)
        doc = res1.document

        assert doc.source_attachment == att1
        assert list(doc.source_attachments.all()) == [att1]

        # Second attachment with identical content reuses document and appends to M2M
        att2 = _make_attachment(user, filename="version2.pdf", segments=_DIGITAL_SEGS)
        res2 = ingest_attachment_to_knowledge(att2, mode=KB)
        assert res2.duplicate is True

        linked_ids = set(doc.source_attachments.values_list("id", flat=True))
        assert att1.id in linked_ids
        assert att2.id in linked_ids

    def test_deleting_one_attachment_preserves_document_and_other_association(self):
        user = User.objects.create_user(email="cleanup_founder@example.com", password="x")
        att1 = _make_attachment(user, filename="f1.pdf", segments=_DIGITAL_SEGS)
        doc = ingest_attachment_to_knowledge(att1, mode=KB).document

        att2 = _make_attachment(user, filename="f2.pdf", segments=_DIGITAL_SEGS)
        ingest_attachment_to_knowledge(att2, mode=KB)

        # Delete att1
        att1.delete()

        doc.refresh_from_db()
        assert doc.status == Document.Status.INDEXED
        assert Chunk.objects.filter(document=doc).exists()
        # att2 is still in source_attachments
        assert list(doc.source_attachments.all()) == [att2]


# ==============================================================================
# C. Refuse unqualified image-to-KB ingestion & safe partial processing
# ==============================================================================
@pytest.mark.django_db
class TestImageToKBGate:

    def test_image_only_attachment_rejected_from_kb(self):
        user = User.objects.create_user(email="imguser@example.com", password="x")
        att = _make_attachment(
            user, filename="poster.png", is_image=True,
            content_type="image/png",
            segments=[{"text": "Simulated poster copy", "method": "vision_analysis"}],
            text="Simulated poster copy"
        )
        res = ingest_attachment_to_knowledge(att, mode=KB)
        assert res.persisted is False
        assert res.document is None
        assert "restricted until real vision qualification" in res.reason
        assert Document.objects.count() == 0

    def test_image_derived_segments_rejected_from_kb(self):
        user = User.objects.create_user(email="visionseg@example.com", password="x")
        att = _make_attachment(
            user, filename="findings.pdf",
            segments=[{"text": "Poster header", "method": "vision_analysis"}],
        )
        res = ingest_attachment_to_knowledge(att, mode=KB)
        assert res.persisted is False
        assert "restricted until real vision qualification" in res.reason

    def test_pure_scanned_pdf_rejected_from_kb(self):
        user = User.objects.create_user(email="scanuser@example.com", password="x")
        att = _make_attachment(user, filename="scanned.pdf", segments=_OCR_SEGS)
        res = ingest_attachment_to_knowledge(att, mode=KB)
        assert res.persisted is False
        assert res.document is None
        assert "scanned/OCR-derived content is restricted" in res.reason
        assert Document.objects.count() == 0

    def test_ordinary_digital_text_pdf_indexes_successfully(self):
        user = User.objects.create_user(email="digitaluser@example.com", password="x")
        att = _make_attachment(user, filename="digital.pdf", segments=_DIGITAL_SEGS)
        res = ingest_attachment_to_knowledge(att, mode=KB)
        assert res.persisted is True
        assert res.document.status == Document.Status.INDEXED
        assert res.document.chunks.count() > 0

    def test_mixed_document_safe_partial_processing(self):
        user = User.objects.create_user(email="mixeduser@example.com", password="x")
        att = _make_attachment(user, filename="hybrid.pdf", segments=_MIXED_SEGS)
        res = ingest_attachment_to_knowledge(att, mode=KB)

        assert res.persisted is True
        doc = res.document
        assert doc.status == Document.Status.INDEXED
        assert "Partial indexing completed: excluded 1 unqualified image/OCR segments; indexed 1 digital text segments." in res.reason

        chunks = list(doc.chunks.all())
        assert len(chunks) == 1
        assert "Digital Section" in chunks[0].text
        assert "Unverified OCR Scan" not in chunks[0].text


# ==============================================================================
# D. Document Tab privacy correction (same-organization isolation)
# ==============================================================================
@pytest.mark.django_db
class TestDocumentTabPrivacy:

    def setup_method(self):
        self.client = APIClient()
        self.company = Organization.objects.create(name="Acme Corp India")
        self.alice = User.objects.create_user(email="alice@acmecorp.in", password="x")
        self.bob = User.objects.create_user(email="bob@acmecorp.in", password="x")
        Membership.objects.create(organization=self.company, user=self.alice, role=Organization.Role.MEMBER)
        Membership.objects.create(organization=self.company, user=self.bob, role=Organization.Role.MEMBER)

    def test_private_document_hidden_from_other_org_member(self):
        # Alice uploads a private document
        doc_alice = Document.objects.create(
            owner=self.alice,
            organization=self.company,
            title="Alice Private Research.pdf",
            visibility=Document.Visibility.PRIVATE,
            status=Document.Status.INDEXED,
            source="Upload",
        )
        Chunk.objects.create(document=doc_alice, ordinal=0, text="Alice secret facts")

        # Bob logs in and lists documents
        self.client.force_authenticate(user=self.bob)
        res = self.client.get("/v1/documents")
        assert res.status_code == status.HTTP_200_OK

        returned_ids = [item["id"] for item in res.data.get("results", res.data)]
        assert str(doc_alice.id) not in returned_ids, "Bob must NOT see Alice's private document in list"

        # Bob tries to retrieve Alice's private document directly
        detail_res = self.client.get(f"/v1/documents/{doc_alice.id}")
        assert detail_res.status_code == status.HTTP_404_NOT_FOUND, "Direct retrieval must 404"

        # Bob tries to retrieve chunks of Alice's private document
        chunks_res = self.client.get(f"/v1/documents/{doc_alice.id}/chunks")
        assert chunks_res.status_code == status.HTTP_404_NOT_FOUND, "Chunks retrieval must 404"

        # Bob tries to delete Alice's private document
        del_res = self.client.delete(f"/v1/documents/{doc_alice.id}")
        assert del_res.status_code == status.HTTP_404_NOT_FOUND, "Delete attempt must 404"

        # Verify doc still exists untouched
        doc_alice.refresh_from_db()
        assert doc_alice.status == Document.Status.INDEXED

    def test_explicitly_shared_document_visible_to_org_members(self):
        # Alice creates an explicitly shared document in the org
        shared_doc = Document.objects.create(
            owner=self.alice,
            organization=self.company,
            title="Acme Company Handbook.pdf",
            visibility=Document.Visibility.SHARED,
            status=Document.Status.INDEXED,
            source="Admin",
        )
        Chunk.objects.create(document=shared_doc, ordinal=0, text="Company policy")

        # Bob logs in and lists documents
        self.client.force_authenticate(user=self.bob)
        res = self.client.get("/v1/documents")
        assert res.status_code == status.HTTP_200_OK

        returned_ids = [item["id"] for item in res.data.get("results", res.data)]
        assert str(shared_doc.id) in returned_ids, "Bob should see explicitly shared company documents"

        # Bob can view detail
        detail_res = self.client.get(f"/v1/documents/{shared_doc.id}")
        assert detail_res.status_code == status.HTTP_200_OK

        # But Bob cannot delete Alice's shared document
        del_res = self.client.delete(f"/v1/documents/{shared_doc.id}")
        assert del_res.status_code == status.HTTP_403_FORBIDDEN, "Non-owner non-admin cannot delete shared document"

"""Indexing happens off the request.

Embedding is one network call per chunk, so a fifty-page PDF is a hundred calls. Doing
that inside the upload means the request outlives the gateway's patience and the person
loses the file — on a phone, on a slow connection, with no idea why.

The upload now stores the document and returns immediately; a task indexes it and leaves a
status the interface can show. These tests pin both halves.
"""
from __future__ import annotations

import pytest
from django.urls import reverse

from apps.knowledge.ingestion import create_document, process_document
from apps.knowledge.models import Document

pytestmark = pytest.mark.django_db

TEXT = "Rent is 18000 a month. Break-even is 40 cups a day. " * 20


class TestTheSplit:
    def test_creating_is_fast_and_does_not_embed(self, user):
        """The upload must not wait for the embedder."""
        document = create_document(owner=user, title="Plan", text=TEXT)
        assert document.status is Document.Status.PENDING
        assert document.chunks.count() == 0
        assert document.pending_text, "the body must be held until indexing runs"

    def test_processing_indexes_it(self, user):
        document = create_document(owner=user, title="Plan", text=TEXT)
        processed = process_document(document.id)
        assert processed.status is Document.Status.INDEXED
        assert processed.chunks.count() > 0
        assert processed.pending_text == "", "the body should be released once indexed"

    def test_processing_twice_is_safe(self, user):
        """A task that is retried must not double the chunks."""
        document = create_document(owner=user, title="Plan", text=TEXT)
        process_document(document.id)
        first = document.chunks.count()
        process_document(document.id)
        assert Document.objects.get(pk=document.pk).chunks.count() == first

    def test_a_document_with_no_text_fails_with_a_reason(self, user):
        document = create_document(owner=user, title="Empty", text="   ")
        processed = process_document(document.id)
        assert processed.status is Document.Status.FAILED
        assert processed.failure_reason, "a failure with no reason is unactionable"


class TestTheUploadEndpoint:
    def test_upload_returns_accepted_not_created(self, auth_client):
        """202, because the work may not be done yet. 201 would be a lie."""
        response = auth_client.post(
            reverse("document-list"), {"text": TEXT, "title": "Plan"}, format="json")
        assert response.status_code == 202
        assert response.json()["status"] in {"pending", "processing", "indexed"}

    def test_the_status_is_visible_so_the_client_can_poll(self, auth_client):
        response = auth_client.post(
            reverse("document-list"), {"text": TEXT, "title": "Plan"}, format="json")
        body = response.json()
        assert "status" in body
        assert "failure_reason" in body

    def test_an_unsupported_file_is_refused_immediately(self, auth_client):
        """Extraction stays in the request on purpose: a bad file should fail where the
        person can see why, not silently in a queue."""
        from django.core.files.uploadedfile import SimpleUploadedFile

        upload = SimpleUploadedFile("notes.xyz", b"not a document", content_type="text/plain")
        response = auth_client.post(
            reverse("document-list"), {"file": upload}, format="multipart")
        assert response.status_code == 415

    def test_an_indexed_document_is_retrievable(self, auth_client):
        response = auth_client.post(
            reverse("document-list"), {"text": TEXT, "title": "Plan"}, format="json")
        document_id = response.json()["id"]
        detail = auth_client.get(reverse("document-detail", args=[document_id]))
        assert detail.status_code == 200
        assert detail.json()["status"] == "indexed"

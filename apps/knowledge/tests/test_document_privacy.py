"""Stage B correction #4 — Document Tab tenant privacy.

A private Knowledge Base document must never be listed, retrieved, inspected (chunks),
deleted, or reprocessed by another user who merely shares the same organisation.
"""
import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.knowledge.models import Chunk, Document
from apps.organisations.models import Membership, Organization


@pytest.fixture
def shared_org(db):
    org = Organization.objects.create(name="Acme Foods")
    UserModel = get_user_model()
    a = UserModel.objects.create_user(email="owner@acme.co", password="x")
    b = UserModel.objects.create_user(email="colleague@acme.co", password="x")
    Membership.objects.create(organization=org, user=a, role=Organization.Role.MEMBER)
    Membership.objects.create(organization=org, user=b, role=Organization.Role.MEMBER)
    return org, a, b


def _doc(owner, org, *, visibility, title):
    doc = Document.objects.create(
        owner=owner, organization=org, title=title,
        visibility=visibility, status=Document.Status.INDEXED)
    Chunk.objects.create(document=doc, ordinal=0, text="launch budget 7 lakh content",
                         access_scope="company_private")
    return doc


def _private_doc(owner, org):
    return _doc(owner, org, visibility=Document.Visibility.PRIVATE, title="A's confidential plan")


def _list_ids(resp_json):
    rows = resp_json.get("results") if isinstance(resp_json, dict) else resp_json
    return [d["id"] for d in rows]


@pytest.mark.django_db
def test_same_org_colleague_cannot_access_private_document(shared_org):
    org, a, b = shared_org
    doc = _private_doc(a, org)

    client = APIClient()
    client.force_authenticate(user=b)

    # LIST — A's private doc must not appear in B's Document Tab.
    listed = client.get("/v1/documents").json()
    ids = [d["id"] for d in (listed.get("results") if isinstance(listed, dict) else listed)]
    assert str(doc.id) not in ids

    # RETRIEVE / inspect CHUNKS / DELETE / REPROCESS — all denied (404: not in B's queryset).
    assert client.get(f"/v1/documents/{doc.id}").status_code == 404
    assert client.get(f"/v1/documents/{doc.id}/chunks").status_code == 404
    assert client.delete(f"/v1/documents/{doc.id}").status_code == 404
    assert client.post(f"/v1/documents/{doc.id}/reprocess").status_code == 404

    # A's document is untouched by B's attempts.
    doc.refresh_from_db()
    assert doc.status == Document.Status.INDEXED
    assert Chunk.objects.filter(document=doc).exists()


@pytest.mark.django_db
def test_owner_can_still_access_their_document(shared_org):
    org, a, _b = shared_org
    doc = _private_doc(a, org)
    client = APIClient()
    client.force_authenticate(user=a)
    assert client.get(f"/v1/documents/{doc.id}").status_code == 200
    assert client.get(f"/v1/documents/{doc.id}/chunks").status_code == 200
    assert str(doc.id) in _list_ids(client.get("/v1/documents").json())


@pytest.mark.django_db
def test_explicitly_shared_document_is_readable_but_not_writable_by_others(shared_org):
    """The other side of the permission model: an explicitly SHARED document IS visible to
    another member for reading, but writes stay owner-only.

    SALAAR has no user-facing 'share my upload' action — SHARED is the ecosystem corpus,
    written only by an administrator / source refresh and owned by the system account. So we
    create it the way that authorisation path does (system owner, org-null), not by a user
    flipping a visibility field on their own private upload (the upload path always forces
    PRIVATE — see test_knowledge_base_persists_and_indexes_with_provenance)."""
    from apps.knowledge.sources import system_owner

    org, a, b = shared_org
    doc = Document.objects.create(
        owner=system_owner(), organization=None, title="Ecosystem playbook",
        visibility=Document.Visibility.SHARED, status=Document.Status.INDEXED)
    Chunk.objects.create(document=doc, ordinal=0, text="public ecosystem guidance",
                         access_scope="public")

    client = APIClient()
    client.force_authenticate(user=b)
    # Read access is allowed for a shared document.
    assert str(doc.id) in _list_ids(client.get("/v1/documents").json())
    assert client.get(f"/v1/documents/{doc.id}").status_code == 200
    assert client.get(f"/v1/documents/{doc.id}/chunks").status_code == 200
    # But a non-owner still cannot delete or reprocess it (owner-only writes → 403).
    assert client.delete(f"/v1/documents/{doc.id}").status_code == 403
    assert client.post(f"/v1/documents/{doc.id}/reprocess").status_code == 403
    doc.refresh_from_db()
    assert doc.status == Document.Status.INDEXED

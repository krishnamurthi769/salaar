"""Tenant isolation, and the shared ecosystem corpus.

These are the tests that matter most: a private document must never leak to another
account, and a shared one must be visible to every account without a per-user copy.
"""
import pytest

from apps.knowledge.ingestion import ingest_document
from apps.knowledge.models import Document
from apps.knowledge.retrieval import retrieve


def ingest(*, owner, title, text, **kwargs):
    return ingest_document(owner=owner, title=title, text=text, **kwargs)


@pytest.mark.django_db
def test_a_private_document_is_invisible_to_another_account(user, fresh_user):
    ingest(owner=user, title="Private note",
           text="Our confidential margin is nine percent on every delivery order.")
    result = retrieve(query="confidential margin delivery order", owner=fresh_user)
    assert result.evidence == [], "another account must not see a private document"


@pytest.mark.django_db
def test_the_owner_can_retrieve_their_own_document(user):
    ingest(owner=user, title="Private note",
           text="Our confidential margin is nine percent on every delivery order.")
    result = retrieve(query="confidential margin delivery order", owner=user)
    assert result.evidence, "the owner must see their own document"


@pytest.mark.django_db
def test_a_shared_document_is_visible_to_every_account(user, fresh_user):
    ingest(owner=user, title="Ecosystem bulletin",
           text="DPIIT recognised 1200 new startups this quarter across India.",
           visibility=Document.Visibility.SHARED, access_scope="public",
           sensitivity=Document.Sensitivity.PUBLIC)
    for account in (user, fresh_user):
        result = retrieve(query="DPIIT recognised new startups", owner=account)
        assert result.evidence, f"{account.email} should see the shared corpus"


@pytest.mark.django_db
def test_a_failed_document_is_never_retrievable(user):
    document = ingest(owner=user, title="Broken", text="Some text that never indexed.")
    Document.objects.filter(id=document.id).update(status=Document.Status.FAILED)
    result = retrieve(query="Some text that never indexed", owner=user)
    assert result.evidence == []


@pytest.mark.django_db
def test_a_pending_document_is_never_retrievable(user):
    document = ingest(owner=user, title="Pending", text="Some text still processing.")
    Document.objects.filter(id=document.id).update(status=Document.Status.PROCESSING)
    assert retrieve(query="Some text still processing", owner=user).evidence == []


@pytest.mark.django_db
def test_a_confidential_document_is_out_of_scope_for_a_public_query(user):
    """Scope is enforced in the query, not after it."""
    ingest(owner=user, title="Board pack", text="The board approved the raise on Tuesday.",
           access_scope="company_private")
    result = retrieve(query="board approved the raise", owner=user, scopes=("public",))
    assert result.evidence == []

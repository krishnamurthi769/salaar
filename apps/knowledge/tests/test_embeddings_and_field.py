import pytest

from apps.knowledge.embeddings import FakeEmbedder, get_embedder
from apps.knowledge.models import Chunk, Document


def test_fake_embedder_is_deterministic_and_normalised():
    embedder = FakeEmbedder(64)
    first = embedder.embed(["market demand in Hyderabad"])[0]
    second = embedder.embed(["market demand in Hyderabad"])[0]
    assert first == second
    assert len(first) == 64
    assert abs(sum(v * v for v in first) - 1.0) < 1e-9


def test_shared_vocabulary_scores_higher_than_unrelated_text():
    embedder = FakeEmbedder(256)
    query, related, unrelated = embedder.embed([
        "market demand for food delivery",
        "demand for food delivery in the market",
        "registration of a private limited company",
    ])
    from apps.knowledge.index import cosine

    assert cosine(query, related) > cosine(query, unrelated)


def test_default_embedder_is_the_fake_one_without_keys():
    assert get_embedder().name == "fake"


@pytest.mark.django_db
def test_vector_field_round_trips_a_vector(user):
    """At the real width. PostgreSQL enforces the column's dimension, so a three-element
    vector would be rejected there while SQLite happily stored it — the test would pass
    on the wrong database and the bug would surface in production."""
    from django.conf import settings

    document = Document.objects.create(owner=user, title="d")
    vector = [round(0.001 * i, 4) for i in range(settings.EMBEDDING_DIMENSIONS)]
    chunk = Chunk.objects.create(document=document, ordinal=0, text="t", embedding=vector)
    fetched = Chunk.objects.get(pk=chunk.pk)
    assert fetched.embedding == pytest.approx(vector)


def test_a_wrong_width_vector_is_refused_on_postgres(user):
    """A mismatched embedding must fail at write, not become unsearchable data."""
    from django.conf import settings
    from django.db import connection

    if connection.vendor != "postgresql":
        pytest.skip("dimension is only enforced by PostgreSQL")

    document = Document.objects.create(owner=user, title="d")
    with pytest.raises(Exception) as caught:
        Chunk.objects.create(document=document, ordinal=0, text="t", embedding=[0.1, 0.2])
    assert str(settings.EMBEDDING_DIMENSIONS) in str(caught.value)

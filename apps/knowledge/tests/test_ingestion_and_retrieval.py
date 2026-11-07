from pathlib import Path

import pytest
from django.utils import timezone

from apps.knowledge.eval_data import CORPUS
from apps.knowledge.ingestion import ingest_document
from apps.knowledge.models import Chunk, Document
from apps.knowledge.retrieval import retrieve

EV = "Demand for electric vehicle servicing in Hyderabad is rising. Seven operators serve the city."
FOOD = "A cloud kitchen spends thirty percent of revenue on delivery and packaging."


def _ingest(owner, title, text, source_ref, age_days=5):
    from datetime import timedelta

    return ingest_document(
        owner=owner, title=title, text=text, source=source_ref,
        source_date=timezone.now() - timedelta(days=age_days),
    )


@pytest.mark.django_db
def test_ingestion_creates_indexed_chunks_with_provenance(user):
    document = _ingest(user, "EV market", EV, "ev.md")
    assert document.status == Document.Status.INDEXED
    chunks = document.chunks.all()
    assert chunks.count() >= 1
    assert all(chunk.embedding for chunk in chunks)
    assert chunks.first().source_ref == "ev.md"


@pytest.mark.django_db
def test_retrieval_returns_the_relevant_document_first(user):
    _ingest(user, "EV market", EV, "ev.md")
    _ingest(user, "Kitchen economics", FOOD, "food.md")
    result = retrieve(query="electric vehicle servicing demand in Hyderabad", owner=user, top_k=3)
    assert result.found
    assert result.evidence[0].title == "EV market"
    assert result.as_of is not None


@pytest.mark.django_db
def test_retrieval_never_crosses_users(second_user):
    _ingest(second_user, "Secret doc", "proprietary margins for the founders only", "s.md")
    result = retrieve(query="proprietary margins", owner=second_user, top_k=3)
    assert result.found
    # The same query as a different user must return nothing.
    from django.contrib.auth import get_user_model

    other = get_user_model().objects.create_user(email="intruder@example.com", password="x" * 12)
    assert retrieve(query="proprietary margins", owner=other, top_k=3).evidence == []


@pytest.mark.django_db
def test_an_old_document_is_flagged_stale_and_down_ranked(user):
    _ingest(user, "Fresh EV note", EV, "fresh.md", age_days=5)
    _ingest(user, "Ancient EV note", EV, "old.md", age_days=1500)
    result = retrieve(query="electric vehicle servicing demand Hyderabad", owner=user, top_k=2)
    titles = [item.title for item in result.evidence]
    assert titles[0] == "Fresh EV note"
    assert any(item.stale for item in result.evidence)
    assert result.stale_count >= 1


@pytest.mark.django_db
def test_retrieval_is_empty_when_there_is_no_corpus(user):
    result = retrieve(query="anything at all", owner=user, top_k=3)
    assert result.evidence == []
    assert result.as_of is None


@pytest.mark.django_db
def test_the_whole_corpus_ingests(user):
    for entry in CORPUS:
        _ingest(user, entry["title"], entry["text"], entry["source_ref"], entry["age_days"])
    assert Document.objects.filter(owner=user, status="indexed").count() == len(CORPUS)
    assert Chunk.objects.filter(document__owner=user).count() >= len(CORPUS)


def test_the_error_names_the_file_the_person_actually_sent():
    """The message named `suffix` from a loop that had already finished, so every failure
    claimed ".docx" — even for a .png — and contradicted the list inside it."""
    from apps.knowledge.extract import UnsupportedDocumentType, extract_text

    # only formats we genuinely cannot read reach this path
    for name, expected in [("screenshot.png", ".png"), ("notes.xyz", ".xyz"),
                           ("archive.7z", ".7z")]:
        with pytest.raises(UnsupportedDocumentType) as ctx:
            extract_text(name, b"contents")
        assert expected in str(ctx.value), f"{name} should name {expected}"


def test_an_image_is_described_as_an_image_not_as_unreadable():
    from apps.knowledge.extract import UnsupportedDocumentType, extract_text

    with pytest.raises(UnsupportedDocumentType) as ctx:
        extract_text("screenshot.png", b"\x89PNG")
    message = str(ctx.value)
    assert "image" in message
    assert "cannot read pictures yet" in message


def test_a_powerpoint_deck_is_readable():
    """Founders send decks. The text of every slide should reach the index."""
    from apps.knowledge.extract import SUPPORTED, extract_text

    assert ".pptx" in SUPPORTED
    deck = Path("/scratch/input/Starto_AI_Pitch_Deck.pptx")
    if deck.exists():
        text = extract_text("deck.pptx", deck.read_bytes())
        assert "--- Slide 1 ---" in text
        assert len(text) > 300

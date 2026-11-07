"""The live-source seam, and the honest behaviour when nothing is configured."""
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone

from apps.knowledge import sources
from apps.knowledge.ingestion import ingest_document
from apps.knowledge.sources import FetchedDocument


class FakeSource:
    name = "fake-source"

    def fetch(self):
        return [FetchedDocument(title="Live note", text="Demand is rising in Hyderabad.",
                                source_ref="live.md", source_date=timezone.now())]


@pytest.fixture(autouse=True)
def clean_registry():
    sources.clear()
    yield
    sources.clear()


@pytest.mark.django_db
def test_with_no_source_registered_nothing_is_refreshed(user):
    summary = sources.ingest_all(owner=user)
    assert summary["sources"] == []
    assert summary["documents"] == 0


@pytest.mark.django_db
def test_a_registered_source_is_ingested(user):
    sources.register(FakeSource())
    summary = sources.ingest_all(owner=user)
    assert summary["documents"] == 1
    assert sources.registered() == ["fake-source"]


@pytest.mark.django_db
def test_a_broken_source_does_not_stop_the_run(user):
    class Broken(FakeSource):
        name = "broken"

        def fetch(self):
            raise RuntimeError("upstream is down")

    sources.register(Broken())
    summary = sources.ingest_all(owner=user)
    assert summary["documents"] == 0


@pytest.mark.django_db
def test_stale_documents_are_reported(user):
    ingest_document(owner=user, title="Old note", text="Old market data.",
                    source="old.md", source_date=timezone.now() - timedelta(days=900))
    ingest_document(owner=user, title="Fresh note", text="New market data.",
                    source="new.md", source_date=timezone.now())
    stale = sources.stale_documents(owner=user)
    assert [d.title for d in stale] == ["Old note"]


@pytest.mark.django_db
def test_the_command_reports_the_gap_rather_than_pretending(capsys):
    call_command("reingest_sources")
    output = capsys.readouterr().out
    assert "No live sources are configured" in output
    assert "D10" in output


@pytest.mark.django_db
def test_the_sources_command_explains_what_is_missing(capsys):
    call_command("sources")
    output = capsys.readouterr().out
    assert "No sources are configured" in output
    assert "KNOWLEDGE_SOURCES" in output

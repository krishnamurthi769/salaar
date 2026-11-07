"""The refresh cycle: conditional requests, change detection, versioning, isolation."""
import httpx
import pytest

from apps.knowledge.fetching import HttpFetcher
from apps.knowledge.models import Document, KnowledgeSource
from apps.knowledge.sources import (
    build_adapter,
    refresh_all,
    refresh_source,
    sync_from_settings,
    system_owner,
)

FEED_V1 = b"""<?xml version="1.0"?><rss version="2.0"><channel>
  <item><title>Market note</title><link>https://example.com/1</link>
  <pubDate>Wed, 01 Oct 2026 09:30:00 +0530</pubDate>
  <description>Seven operators serve the city.</description></item>
</channel></rss>"""

FEED_V2 = FEED_V1.replace(b"Seven operators serve the city.",
                          b"Nine operators serve the city, and demand is rising.")


def make_source(**overrides):
    defaults = {
        "name": "test-feed", "kind": KnowledgeSource.Kind.RSS,
        "url": "https://example.com/feed.xml", "enabled": True,
        "visibility": Document.Visibility.SHARED, "access_scope": "public",
        "sensitivity": Document.Sensitivity.PUBLIC,
    }
    defaults.update(overrides)
    return KnowledgeSource.objects.create(**defaults)


def transport_for(responses):
    """Serve a list of (status, body, headers) in order, then repeat the last."""
    state = {"i": 0}

    def handler(request):
        index = min(state["i"], len(responses) - 1)
        state["i"] += 1
        status, body, headers = responses[index]
        return httpx.Response(status, content=body, headers=headers)

    return httpx.MockTransport(handler)


def fetcher_for(responses):
    return HttpFetcher(transport=transport_for(responses), min_interval_seconds=0,
                       sleep=lambda _s: None)


@pytest.mark.django_db
def test_the_first_refresh_creates_a_versioned_document():
    source = make_source()
    summary = refresh_source(source, fetcher=fetcher_for([
        (200, FEED_V1, {"content-type": "application/rss+xml", "etag": '"v1"'})]))

    assert summary["created"] == 1
    document = Document.objects.get(source_name="test-feed")
    assert document.version == 1
    assert document.status == Document.Status.INDEXED
    assert document.visibility == Document.Visibility.SHARED
    assert document.external_id == "https://example.com/1"
    assert len(document.content_hash) == 64
    assert document.chunks.count() > 0, "the document must be retrievable"

    source.refresh_from_db()
    assert source.last_status == KnowledgeSource.Status.OK
    assert source.state["etag"] == '"v1"'


@pytest.mark.django_db
def test_an_unchanged_feed_costs_one_conditional_request_and_writes_nothing():
    source = make_source()
    refresh_source(source, fetcher=fetcher_for([
        (200, FEED_V1, {"content-type": "application/rss+xml", "etag": '"v1"'})]))
    source.refresh_from_db()

    seen = {}

    def handler(request):
        seen.update(request.headers)
        return httpx.Response(304)

    summary = refresh_source(source, fetcher=HttpFetcher(
        transport=httpx.MockTransport(handler), min_interval_seconds=0,
        sleep=lambda _s: None))

    assert seen["if-none-match"] == '"v1"', "the etag must be sent back"
    assert summary["created"] == 0 and summary["updated"] == 0
    assert Document.objects.filter(source_name="test-feed").count() == 1


@pytest.mark.django_db
def test_changed_content_creates_a_new_version_and_supersedes_the_old_one():
    source = make_source()
    refresh_source(source, fetcher=fetcher_for([
        (200, FEED_V1, {"content-type": "application/rss+xml"})]))

    summary = refresh_source(source, fetcher=fetcher_for([
        (200, FEED_V2, {"content-type": "application/rss+xml"})]))
    assert summary["updated"] == 1

    versions = list(Document.objects.filter(source_name="test-feed").order_by("version"))
    assert [d.version for d in versions] == [1, 2]
    assert versions[0].status == Document.Status.SUPERSEDED
    assert versions[0].superseded_by_id == versions[1].id
    assert versions[1].status == Document.Status.INDEXED


@pytest.mark.django_db
def test_a_superseded_version_is_not_retrievable():
    from apps.knowledge.retrieval import retrieve

    source = make_source()
    refresh_source(source, fetcher=fetcher_for([
        (200, FEED_V1, {"content-type": "application/rss+xml"})]))
    refresh_source(source, fetcher=fetcher_for([
        (200, FEED_V2, {"content-type": "application/rss+xml"})]))

    result = retrieve(query="operators serve the city", owner=system_owner())
    texts = " ".join(item.text for item in result.evidence)
    assert "Nine operators" in texts
    assert "Seven operators" not in texts, "the stale version must not be served"


@pytest.mark.django_db
def test_a_broken_source_fails_alone_and_records_why():
    good = make_source(name="good")
    bad = make_source(name="bad", url="https://example.com/broken")

    def handler(request):
        if "broken" in str(request.url):
            return httpx.Response(500)
        return httpx.Response(200, content=FEED_V1,
                              headers={"content-type": "application/rss+xml"})

    summary = refresh_all(fetcher=HttpFetcher(
        transport=httpx.MockTransport(handler), min_interval_seconds=0,
        sleep=lambda _s: None, max_retries=1))

    assert summary["created"] == 1, "the healthy source must still run"
    bad.refresh_from_db()
    good.refresh_from_db()
    assert bad.last_status == KnowledgeSource.Status.FAILED
    assert bad.last_error
    assert good.last_status == KnowledgeSource.Status.OK


@pytest.mark.django_db
def test_a_disabled_source_is_skipped():
    source = make_source(enabled=False)
    summary = refresh_source(source)
    assert summary["status"] == KnowledgeSource.Status.DISABLED
    assert Document.objects.count() == 0


@pytest.mark.django_db
def test_configuration_typos_do_not_crash_the_adapter():
    """An unknown config key is ignored, not passed to the adapter constructor."""
    source = make_source(config={"limit": 5, "nonsense": True})
    adapter = build_adapter(source)
    assert adapter.limit == 5
    assert not hasattr(adapter, "nonsense")


@pytest.mark.django_db
def test_sources_are_configured_from_settings(settings):
    settings.KNOWLEDGE_SOURCES = [
        {"name": "ecosystem", "kind": "rss", "url": "https://example.com/feed.xml",
         "config": {"limit": 10}},
    ]
    result = sync_from_settings()
    assert result["created"] == 1
    source = KnowledgeSource.objects.get(name="ecosystem")
    assert source.visibility == Document.Visibility.SHARED
    assert source.access_scope == "public"

    # Idempotent: a second sync updates rather than duplicating.
    assert sync_from_settings()["updated"] == 1
    assert KnowledgeSource.objects.count() == 1


@pytest.mark.django_db
def test_a_malformed_source_entry_is_skipped(settings):
    settings.KNOWLEDGE_SOURCES = [{"name": "bad", "kind": "not-a-kind"}]
    assert sync_from_settings()["created"] == 0
    assert KnowledgeSource.objects.count() == 0

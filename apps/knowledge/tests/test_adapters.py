"""The adapters: RSS, Atom, JSON API and a directory of files."""
from datetime import UTC, datetime

import pytest

from apps.knowledge.adapters.files import FileDropAdapter
from apps.knowledge.adapters.jsonapi import JsonApiAdapter, dig
from apps.knowledge.adapters.rss import parse_feed
from apps.knowledge.adapters.text import html_to_text

RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
  <channel>
    <title>Ecosystem news</title>
    <item>
      <title>DPIIT recognises 1,200 new startups</title>
      <link>https://example.com/a</link>
      <pubDate>Wed, 01 Oct 2026 09:30:00 +0530</pubDate>
      <description><![CDATA[<p>Bengaluru leads with <b>420</b>.</p>]]></description>
      <content:encoded><![CDATA[<p>The total crosses 1.4 lakh.</p>]]></content:encoded>
    </item>
    <item>
      <title>Second item</title>
      <link>https://example.com/b</link>
      <description>Plain text.</description>
    </item>
  </channel>
</rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Funding rounds</title>
  <entry>
    <title>A startup raises 40 crore</title>
    <link rel="alternate" href="https://example.com/f/1"/>
    <published>2026-10-02T06:00:00Z</published>
    <content type="html">&lt;p&gt;Series A, led by an existing investor.&lt;/p&gt;</content>
  </entry>
</feed>"""


def test_rss_items_are_parsed_with_their_metadata():
    items = parse_feed(RSS)
    assert len(items) == 2
    assert items[0].title == "DPIIT recognises 1,200 new startups"
    assert items[0].link == "https://example.com/a"
    assert items[0].published is not None
    assert items[0].published.year == 2026
    assert "Bengaluru leads with 420" in items[0].text
    assert "<p>" not in items[0].text, "markup must be flattened"
    assert "1.4 lakh" in items[0].text, "content:encoded must be included"


def test_atom_entries_are_parsed():
    items = parse_feed(ATOM)
    assert len(items) == 1
    assert items[0].title == "A startup raises 40 crore"
    assert items[0].link == "https://example.com/f/1"
    assert items[0].published == datetime(2026, 10, 2, 6, 0, tzinfo=UTC)
    assert "Series A" in items[0].text


def test_a_non_xml_body_is_rejected():
    from apps.knowledge.fetching import FetchError

    with pytest.raises(FetchError):
        parse_feed(b"not xml at all")


def test_html_to_text_removes_scripts_and_tags():
    text = html_to_text("<p>Hello <b>world</b></p><script>steal()</script><p>Bye</p>")
    assert "Hello world" in text
    assert "steal" not in text
    assert "<" not in text


def test_dig_follows_dotted_paths():
    payload = {"data": {"items": [{"id": 7}]}}
    assert dig(payload, "data.items.0.id") == 7
    assert dig(payload, "data.missing.thing") is None
    assert dig(payload, "") is payload


def test_the_json_adapter_maps_a_configured_shape():
    import httpx

    from apps.knowledge.fetching import HttpFetcher

    body = (b'{"data": {"results": ['
            b'{"ref": "x1", "headline": "GST filing made simpler", '
            b'"body": "<p>New rules apply from April.</p>", "at": "2026-09-30"}]}}')
    fetcher = HttpFetcher(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, content=body,
                                       headers={"content-type": "application/json"})))
    adapter = JsonApiAdapter(
        name="policy", url="https://example.com/api", fetcher=fetcher,
        items_path="data.results", title_field="headline", text_field="body",
        id_field="ref", date_field="at", url_field="",
    )
    documents = adapter.fetch()
    assert len(documents) == 1
    assert documents[0].title == "GST filing made simpler"
    assert "New rules apply" in documents[0].text
    assert documents[0].external_id == "x1"
    assert documents[0].source_date is not None


def test_the_json_adapter_rejects_a_bad_path():
    import httpx

    from apps.knowledge.fetching import FetchError, HttpFetcher

    fetcher = HttpFetcher(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, content=b'{"data": {}}',
                                       headers={"content-type": "application/json"})))
    adapter = JsonApiAdapter(name="p", url="https://e.com", fetcher=fetcher,
                             items_path="data.results")
    with pytest.raises(FetchError, match="not a list"):
        adapter.fetch()


def test_the_file_drop_adapter_ingests_a_directory(tmp_path):
    (tmp_path / "note.md").write_text("Hyderabad EV servicing market note. Seven operators.")
    (tmp_path / "ignore.bin").write_bytes(b"\x00\x01")
    adapter = FileDropAdapter(name="drop", directory=str(tmp_path), pattern="*")
    documents = adapter.fetch()
    assert [d.title for d in documents] == ["Note"]
    assert "Seven operators" in documents[0].text


def test_the_file_drop_adapter_skips_unchanged_files(tmp_path):
    (tmp_path / "note.md").write_text("Some market data.")
    first = FileDropAdapter(name="drop", directory=str(tmp_path))
    assert len(first.fetch()) == 1

    second = FileDropAdapter(name="drop", directory=str(tmp_path), state=first.new_state)
    assert second.fetch() == [], "an unchanged file must not be re-ingested"


def test_a_missing_directory_is_not_an_error(tmp_path):
    adapter = FileDropAdapter(name="drop", directory=str(tmp_path / "nope"))
    assert adapter.fetch() == []

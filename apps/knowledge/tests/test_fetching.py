"""The HTTP layer: conditional requests, retries, limits and rate control."""
import httpx
import pytest

from apps.knowledge.fetching import FetchError, HttpFetcher

RSS = b"<?xml version='1.0'?><rss><channel><item><title>Hi</title></item></channel></rss>"


def fetcher_for(handler, **kwargs):
    kwargs.setdefault("min_interval_seconds", 0)
    kwargs.setdefault("sleep", lambda _seconds: None)
    return HttpFetcher(transport=httpx.MockTransport(handler), **kwargs)


def test_a_successful_fetch_returns_a_body_and_a_hash():
    fetcher = fetcher_for(lambda request: httpx.Response(
        200, content=RSS, headers={"content-type": "application/rss+xml", "etag": '"v1"'}))
    result = fetcher.get("https://example.com/feed.xml")
    assert result.status == 200
    assert result.body == RSS
    assert len(result.content_hash) == 64
    assert result.etag == '"v1"'


def test_a_304_carries_no_body_and_is_not_an_error():
    def handler(request):
        assert request.headers["If-None-Match"] == '"v1"'
        return httpx.Response(304)

    result = fetcher_for(handler).get("https://example.com/feed.xml", etag='"v1"')
    assert result.not_modified is True
    assert result.body == b""


def test_conditional_headers_are_sent_when_we_have_state():
    seen = {}

    def handler(request):
        seen.update(request.headers)
        return httpx.Response(200, content=RSS, headers={"content-type": "text/xml"})

    fetcher_for(handler).get("https://example.com/feed.xml",
                             etag='"v9"', last_modified="Wed, 01 Oct 2026 00:00:00 GMT")
    assert seen["if-none-match"] == '"v9"'
    assert seen["if-modified-since"] == "Wed, 01 Oct 2026 00:00:00 GMT"


def test_a_transient_error_is_retried_and_then_succeeds():
    attempts = {"n": 0}

    def handler(request):
        attempts["n"] += 1
        if attempts["n"] < 3:
            return httpx.Response(503)
        return httpx.Response(200, content=RSS, headers={"content-type": "text/xml"})

    result = fetcher_for(handler, max_retries=3).get("https://example.com/feed.xml")
    assert result.status == 200
    assert attempts["n"] == 3


def test_retries_are_bounded():
    attempts = {"n": 0}

    def handler(request):
        attempts["n"] += 1
        return httpx.Response(500)

    with pytest.raises(FetchError):
        fetcher_for(handler, max_retries=2).get("https://example.com/feed.xml")
    assert attempts["n"] == 2, "must not retry forever"


def test_a_404_is_not_retried():
    attempts = {"n": 0}

    def handler(request):
        attempts["n"] += 1
        return httpx.Response(404)

    with pytest.raises(FetchError):
        fetcher_for(handler, max_retries=3).get("https://example.com/missing")
    assert attempts["n"] == 1, "a 404 will not improve"


def test_a_body_over_the_limit_is_refused():
    big = b"x" * 5000
    fetcher = fetcher_for(
        lambda request: httpx.Response(200, content=big, headers={"content-type": "text/plain"}),
        max_bytes=1000)
    with pytest.raises(FetchError, match="limit"):
        fetcher.get("https://example.com/big.txt")


def test_an_unexpected_content_type_is_refused():
    fetcher = fetcher_for(lambda request: httpx.Response(
        200, content=b"%PDF-1.4", headers={"content-type": "application/pdf"}))
    with pytest.raises(FetchError, match="content type"):
        fetcher.get("https://example.com/file.pdf")


def test_a_network_error_becomes_a_fetch_error():
    def handler(request):
        raise httpx.ConnectError("no route to host")

    with pytest.raises(FetchError):
        fetcher_for(handler, max_retries=2).get("https://example.com/feed.xml")


def test_two_urls_on_one_host_are_rate_limited():
    slept: list[float] = []
    clock = {"now": 0.0}

    def tick(seconds):
        slept.append(seconds)
        clock["now"] += seconds

    fetcher = HttpFetcher(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=RSS,
                                           headers={"content-type": "text/xml"})),
        min_interval_seconds=1.0, clock=lambda: clock["now"], sleep=tick)
    fetcher.get("https://example.com/a.xml")
    fetcher.get("https://example.com/b.xml")
    assert slept and slept[0] == pytest.approx(1.0, abs=0.01)


def test_different_hosts_are_not_rate_limited_against_each_other():
    slept: list[float] = []
    fetcher = HttpFetcher(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=RSS,
                                           headers={"content-type": "text/xml"})),
        min_interval_seconds=5.0, clock=lambda: 0.0, sleep=slept.append)
    fetcher.get("https://a.example.com/x.xml")
    fetcher.get("https://b.example.com/x.xml")
    assert slept == []

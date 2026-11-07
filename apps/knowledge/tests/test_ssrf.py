"""A knowledge source must be on the public internet.

The fetcher had a content-type allow-list, a size cap and a rate limit, but never checked
where it was being sent — so a source URL could reach cloud metadata or the local network
and the result would be quoted back to the user as a citation. Raised as R-03 in the
engineering audit; the finding was correct.
"""
from unittest.mock import patch

import pytest
from django.test import TestCase, override_settings

from apps.knowledge.fetching import FetchError, assert_fetchable

# The suite sets SOURCE_FETCH_ALLOW_PRIVATE=True so it can serve feeds from a local port.
# These tests are about the guard, so they turn that escape hatch off.
enforcing = override_settings(SOURCE_FETCH_ALLOW_PRIVATE=False)


def _resolves_to(*addresses):
    return patch("apps.knowledge.fetching.socket.getaddrinfo",
                 return_value=[(2, 1, 6, "", (a, 0)) for a in addresses])


@enforcing
class TestWhatCannotBeFetched(TestCase):
    def test_only_http_and_https(self):
        for url in ["file:///etc/passwd", "ftp://example.com/x", "data:text/plain,hi",
                    "gopher://example.com"]:
            with pytest.raises(FetchError) as ctx:
                assert_fetchable(url)
            assert "http" in str(ctx.value)

    def test_cloud_metadata_is_refused(self):
        with _resolves_to("169.254.169.254"):
            with pytest.raises(FetchError) as ctx:
                assert_fetchable("http://metadata.internal/latest/meta-data/")
        assert "private or reserved" in str(ctx.value)

    def test_the_local_network_is_refused(self):
        for address in ["127.0.0.1", "10.0.0.5", "192.168.1.1", "172.16.0.9", "::1"]:
            with _resolves_to(address):
                with pytest.raises(FetchError):
                    assert_fetchable("http://internal.example/")


@enforcing
class TestWhatCanBeFetched(TestCase):
    def test_a_public_host_is_allowed(self):
        with _resolves_to("93.184.216.34"):
            assert_fetchable("https://example.com/feed.xml")

    def test_a_host_that_does_not_resolve_is_refused_clearly(self):
        with patch("apps.knowledge.fetching.socket.getaddrinfo",
                   side_effect=__import__("socket").gaierror("nope")):
            with pytest.raises(FetchError) as ctx:
                assert_fetchable("https://nonexistent.invalid/feed")
        assert "resolve" in str(ctx.value)

    def test_a_url_with_no_host_is_refused(self):
        with pytest.raises(FetchError):
            assert_fetchable("https:///feed.xml")

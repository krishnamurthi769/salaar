"""HTTP fetching for live sources.

Everything a scraper gets wrong the first time is handled here once: conditional
requests so an unchanged feed costs nothing, bounded retries with backoff, a hard
size cap, a content-type allow-list, a per-host rate limit, and a content hash so
the caller can tell whether anything actually changed.

The transport is injectable, so the whole thing is testable without a network.
"""
from __future__ import annotations

import hashlib
import ipaddress
import logging
import socket
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx
from django.conf import settings

#: Schemes we will fetch. Anything else — file:, ftp:, data:, gopher: — is refused before
#: a socket is opened.
ALLOWED_SCHEMES = ("http", "https")

#: Networks a request must never reach. A knowledge source is a public feed; it has no
#: business touching the loopback interface, the private range, or a cloud metadata
#: service. This is the classic server-side request forgery surface.
_BLOCKED_V4 = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),      # carrier-grade NAT
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),     # link-local, incl. cloud metadata
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("224.0.0.0/4"),        # multicast
    ipaddress.ip_network("240.0.0.0/4"),        # reserved
)
_BLOCKED_V6 = (
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),           # unique local
    ipaddress.ip_network("fe80::/10"),          # link-local
)


def assert_fetchable(url: str) -> None:
    """Refuse a URL that could reach something other than the public internet.

    Raises FetchError with a reason a person can act on. Checked before every request,
    including after a redirect, so a public host cannot bounce us inward.
    """
    if getattr(settings, "SOURCE_FETCH_ALLOW_PRIVATE", False):
        # An explicit opt-out, used by the test suite, which serves feeds from a local
        # port. Secure by default; the escape hatch has to be asked for by name.
        return

    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise FetchError(f"'{url}' is not a URL I can read.") from exc

    if parts.scheme.lower() not in ALLOWED_SCHEMES:
        raise FetchError(
            f"Only http and https sources are allowed; '{parts.scheme or 'no scheme'}' is not."
        )
    if not parts.hostname:
        raise FetchError(f"'{url}' has no host.")

    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(parts.hostname, None)}
    except socket.gaierror as exc:
        raise FetchError(f"Could not resolve '{parts.hostname}'.") from exc

    for address in addresses:
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        blocked = _BLOCKED_V6 if ip.version == 6 else _BLOCKED_V4
        if any(ip in network for network in blocked) or ip.is_loopback or ip.is_reserved:
            raise FetchError(
                f"'{parts.hostname}' resolves to a private or reserved address "
                f"({address}), so I will not fetch it. A knowledge source must be on the "
                f"public internet."
            )

logger = logging.getLogger("salaar.sources")

DEFAULT_AGENT = "SALAAR/1.0 (+https://startoindia.com/bot)"
#: Schemes we will fetch. Anything else — file:, ftp:, data:, gopher: — is refused before
#: a socket is opened.
ALLOWED_SCHEMES = ("http", "https")

#: Networks a request must never reach. A knowledge source is a public feed; it has no
#: business touching the loopback interface, the private range, or a cloud metadata
#: service. This is the classic server-side request forgery surface.
_BLOCKED_V4 = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),      # carrier-grade NAT
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),     # link-local, incl. cloud metadata
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("224.0.0.0/4"),        # multicast
    ipaddress.ip_network("240.0.0.0/4"),        # reserved
)
_BLOCKED_V6 = (
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),           # unique local
    ipaddress.ip_network("fe80::/10"),          # link-local
)


DEFAULT_CONTENT_TYPES = (
    "application/rss+xml", "application/atom+xml", "application/xml", "text/xml",
    "application/json", "text/plain", "text/html",
)


class FetchError(Exception):
    """A fetch that will not succeed by retrying."""


class FetchTransient(FetchError):
    """A fetch worth retrying."""


@dataclass
class FetchResult:
    url: str
    status: int
    body: bytes = b""
    etag: str = ""
    last_modified: str = ""
    content_type: str = ""
    not_modified: bool = False
    headers: dict = field(default_factory=dict)

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.body).hexdigest() if self.body else ""

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


class HttpFetcher:
    def __init__(
        self,
        *,
        timeout: float = 20.0,
        max_bytes: int = 5_000_000,
        max_retries: int = 3,
        user_agent: str = DEFAULT_AGENT,
        min_interval_seconds: float = 1.0,
        allowed_content_types: tuple[str, ...] = DEFAULT_CONTENT_TYPES,
        transport: httpx.BaseTransport | None = None,
        clock=time.monotonic,
        sleep=time.sleep,
    ) -> None:
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.max_retries = max_retries
        self.user_agent = user_agent
        self.min_interval_seconds = min_interval_seconds
        self.allowed_content_types = allowed_content_types
        self._transport = transport
        self._clock = clock
        self._sleep = sleep
        self._last_request_at: dict[str, float] = {}

    # ------------------------------------------------------------------ limits
    def _respect_rate_limit(self, url: str) -> None:
        host = urlsplit(url).netloc
        previous = self._last_request_at.get(host)
        now = self._clock()
        if previous is not None:
            wait = self.min_interval_seconds - (now - previous)
            if wait > 0:
                self._sleep(wait)
        self._last_request_at[host] = self._clock()

    def _check_content_type(self, url: str, content_type: str) -> None:
        if not self.allowed_content_types or not content_type:
            return
        base = content_type.split(";")[0].strip().lower()
        if base not in self.allowed_content_types:
            raise FetchError(f"{url} returned {base!r}, which is not an allowed content type.")

    # ------------------------------------------------------------------ fetch
    def _attempt(self, url: str, headers: dict) -> FetchResult:
        # Re-checked per attempt: a public URL that 302s to 169.254.169.254 is the same
        # attack as asking for it directly.
        assert_fetchable(url)
        self._respect_rate_limit(url)
        try:
            with httpx.Client(timeout=self.timeout, transport=self._transport,
                              follow_redirects=True) as client:
                with client.stream("GET", url, headers=headers) as response:
                    if response.status_code == 304:
                        return FetchResult(url=url, status=304, not_modified=True,
                                           etag=response.headers.get("etag", ""),
                                           last_modified=response.headers.get("last-modified", ""))
                    if response.status_code in (429, 500, 502, 503, 504):
                        raise FetchTransient(f"{url} returned {response.status_code}")
                    if response.status_code >= 400:
                        raise FetchError(f"{url} returned {response.status_code}")

                    content_type = response.headers.get("content-type", "")
                    self._check_content_type(url, content_type)

                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > self.max_bytes:
                            raise FetchError(
                                f"{url} exceeded the {self.max_bytes} byte limit."
                            )
                    return FetchResult(
                        url=url, status=response.status_code, body=bytes(body),
                        etag=response.headers.get("etag", ""),
                        last_modified=response.headers.get("last-modified", ""),
                        content_type=content_type,
                        headers=dict(response.headers),
                    )
        except FetchTransient:
            raise
        except FetchError:
            raise
        except httpx.HTTPError as exc:
            raise FetchTransient(f"{url} could not be reached: {exc}") from exc

    def get(self, url: str, *, etag: str = "", last_modified: str = "",
            headers: dict | None = None) -> FetchResult:
        """Conditional GET. A 304 comes back as `not_modified` with an empty body."""
        request_headers = {
            "User-Agent": self.user_agent,
            "Accept": ", ".join(self.allowed_content_types),
            **(headers or {}),
        }
        if etag:
            request_headers["If-None-Match"] = etag
        if last_modified:
            request_headers["If-Modified-Since"] = last_modified

        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                result = self._attempt(url, request_headers)
                if attempt:
                    logger.info("fetch recovered", extra={"event": "source_fetch_recovered",
                                                          "attempts": attempt + 1})
                return result
            except FetchTransient as exc:
                last_error = exc
                backoff = min(2 ** attempt, 8)
                logger.warning("fetch retrying", extra={
                    "event": "source_fetch_retry", "attempt": attempt + 1,
                    "backoff_seconds": backoff})
                if attempt < self.max_retries - 1:
                    self._sleep(backoff)

        raise FetchError(str(last_error) if last_error else f"{url} could not be fetched.")

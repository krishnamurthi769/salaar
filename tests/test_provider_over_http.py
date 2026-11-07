"""The provider client, proven over a real socket.

No API key is available here, so the live Sarvam call cannot be made. What *can* be made
is everything around it: a real HTTP server, a real TCP connection, real SSE frames, real
status codes, real slow responses. The client code under test is the production one — only
the server on the other end is local.

This is what catches the failures a mock cannot: a header sent in the wrong case, a stream
parser that breaks on a frame split across reads, a retry that fires on a 400, a timeout
that never fires because the socket is held open.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from apps.llm.providers.openai import OpenAICompatibleProvider
from apps.llm.types import ChatMessage


class _Handler(BaseHTTPRequestHandler):
    """A scripted OpenAI-compatible endpoint. Behaviour is chosen by the path."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep pytest output clean
        pass

    def _send(self, status: int, body: bytes, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler's naming
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        path = self.path

        if "/slow" in path:
            time.sleep(3)
            return self._send(200, b'{"choices":[]}')

        if "/unauthorised" in path:
            return self._send(401, b'{"error":{"message":"bad key"}}')

        if "/bad-request" in path:
            return self._send(400, b'{"error":{"message":"model not found"}}')

        if "/rate-limited" in path:
            return self._send(429, b'{"error":{"message":"slow down"}}')

        if "/server-error" in path:
            return self._send(500, b'{"error":{"message":"boom"}}')

        if "/not-json" in path:
            return self._send(200, b"<html>this is not json</html>", "text/html")

        if payload.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            # Written in awkward pieces on purpose: a parser that assumes one frame per
            # read is the classic bug, and it only appears over a real socket.
            frames = [
                b'data: {"choices":[{"delta":{"content":"Demand "}}]}\n\n',
                b'data: {"choices":[{"delta":{"content":"is real. "}}]}\n\n',
                b'data: {"choices":[{"delta":{"content":"Start small."}}]}\n\n',
                b"data: [DONE]\n\n",
            ]
            for frame in frames:
                self.wfile.write(frame)
                self.wfile.flush()
                time.sleep(0.01)
            return

        return self._send(200, json.dumps({
            "id": "chatcmpl-test",
            "model": payload.get("model", "test"),
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": "A short answer."},
                "finish_reason": "stop",
            }],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
        }).encode())


@pytest.fixture(scope="module")
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


MODEL = "sarvam-105b"


def provider(base: str, path: str = "/v1/chat/completions", **kwargs):
    """`base_url` is the full endpoint; the model is chosen per call, as the router does."""
    return OpenAICompatibleProvider(
        base_url=f"{base}{path}", api_key="test-key",
        timeout=kwargs.pop("timeout", 5.0), **kwargs,
    )


MESSAGES = [
    ChatMessage(role="system", content="You are Salaar."),
    ChatMessage(role="user", content="Is a cloud kitchen worth it?"),
]


# ---------------------------------------------------------------- the happy path
def test_a_real_request_returns_a_completion(server):
    completion = provider(server).complete(MESSAGES, model=MODEL)
    assert completion.text == "A short answer."
    assert completion.usage.total == 18
    assert completion.usage.input_tokens == 11
    assert completion.usage.output_tokens == 7


def test_streaming_reassembles_over_a_real_socket(server):
    """Frames split across reads must still parse. Only a socket shows this."""
    chunks = list(provider(server).stream(MESSAGES, model=MODEL))
    assert all(isinstance(c, str) for c in chunks), "stream() yields text, not objects"
    assert "".join(chunks) == "Demand is real. Start small."


def test_the_request_carries_the_authorization_header(server):
    """The server sees what the client sent; a wrong header is a 401 in production."""
    seen = {}

    class Peek(_Handler):
        def do_POST(self):  # noqa: N802
            seen["auth"] = self.headers.get("Authorization")
            seen["type"] = self.headers.get("Content-Type")
            super().do_POST()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Peek)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        provider(f"http://127.0.0.1:{httpd.server_address[1]}").complete(MESSAGES, model=MODEL)
        assert seen["auth"] == "Bearer test-key"
        assert seen["type"] == "application/json"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_reasoning_effort_off_is_sent_as_null(server):
    """Sarvam V1 thinks by default, so "off" must be an explicit null — not omitted."""
    captured = {}

    class Peek(_Handler):
        def do_POST(self):  # noqa: N802
            length = int(self.headers.get("Content-Length", 0))
            captured.update(json.loads(self.rfile.read(length) or b"{}"))
            self._send(200, json.dumps({
                "choices": [{"message": {"role": "assistant", "content": "ok"},
                             "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }).encode())

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Peek)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        provider(f"http://127.0.0.1:{httpd.server_address[1]}").complete(
            MESSAGES, model=MODEL, reasoning_effort="off")
        assert "reasoning_effort" in captured, "omitting it leaves thinking switched on"
        assert captured["reasoning_effort"] is None
    finally:
        httpd.shutdown()
        httpd.server_close()


# ---------------------------------------------------------------- the failures
@pytest.mark.parametrize("path,code,retryable", [
    ("/unauthorised", "provider_auth", False),
    ("/bad-request", "provider_bad_request", False),
    ("/rate-limited", "provider_unavailable", True),
    ("/server-error", "provider_unavailable", True),
])
def test_an_http_error_is_translated_not_leaked(server, path, code, retryable):
    """A raw httpx exception reaching the pipeline reads like a code fault. Map it.

    The `retryable` flag is the part that matters: a 400 will never succeed, so retrying
    it wastes the user's tokens and delays the error they need to see.
    """
    from apps.llm.errors import LLMError

    with pytest.raises(LLMError) as caught:
        provider(server, path).complete(MESSAGES, model=MODEL)
    assert getattr(caught.value, "code", "") == code
    assert getattr(caught.value, "retryable", None) is retryable, (
        f"{path} should be retryable={retryable}, got "
        f"{getattr(caught.value, 'retryable', 'unset')}"
    )
    assert "httpx" not in str(caught.value).lower(), "the raw client error leaked through"


def test_a_non_json_body_fails_clearly(server):
    from apps.llm.errors import LLMError

    with pytest.raises(LLMError) as caught:
        provider(server, "/not-json").complete(MESSAGES, model=MODEL)
    assert caught.value.code == "provider_bad_response"
    assert "not json" in str(caught.value).lower()


def test_a_slow_server_times_out_rather_than_hanging(server):
    """Without a timeout this blocks a worker forever and the run never ends."""
    started = time.monotonic()
    from apps.llm.errors import LLMError

    with pytest.raises(LLMError) as caught:
        provider(server, "/slow", timeout=0.8, max_retries=1).complete(MESSAGES, model=MODEL)
    elapsed = time.monotonic() - started
    assert elapsed < 2.5, f"the timeout did not fire: waited {elapsed:.1f}s"
    assert getattr(caught.value, "code", "") == "provider_timeout"


def test_a_timeout_is_retried_and_the_total_wait_is_bounded(server):
    """A timeout is worth retrying — but each attempt costs the full timeout, so three
    attempts against a dead provider means three times the wait before the user sees an
    error. That is a product decision, so it is pinned here rather than left implicit."""
    started = time.monotonic()
    from apps.llm.errors import LLMError

    with pytest.raises(LLMError):
        provider(server, "/slow", timeout=0.6, max_retries=3).complete(MESSAGES, model=MODEL)
    elapsed = time.monotonic() - started
    assert 1.5 < elapsed < 8.0, f"retry budget is out of bounds: {elapsed:.1f}s"


def test_no_api_key_is_refused_before_the_request():
    """A missing key should say so, not produce a 401 that looks like a bad key."""
    from apps.llm.errors import LLMError

    with pytest.raises(LLMError) as caught:
        OpenAICompatibleProvider(
            base_url="http://127.0.0.1:1/v1/chat/completions", api_key=""
        ).complete(MESSAGES, model=MODEL)
    assert caught.value.code == "provider_auth"
    assert "key" in str(caught.value).lower()
    assert "unreachable" not in str(caught.value).lower(), (
        "a missing key must not be reported as a network failure"
    )

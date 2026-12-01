"""DEF-CC-065 (SIGN-49, found in Phase C QA 2026-12-01): one brief network blip no longer fails a scanned file.

In the real-browser QA run the 3-page scan came back "SALAAR could not read its pages this time": the request to Sarvam
Document AI failed with a ConnectError although the host answered seconds later. Now each call is tried once more after
a short pause. Submitting retries only when the request never reached Sarvam (connection errors: no job exists, nothing
can be charged twice); a read timeout after sending is NOT retried. Status and result reads retry on any transport
error (reading twice changes nothing). A second failure stands. No network.
"""
import io

import httpx
import pytest

from apps.knowledge import sarvam_parse

RESULTS = {"documents": [{"pages": [{"page_num": 1, "blocks": [{"text": "Monthly rent is Rs 48,000.", "reading_order": 1}]}]}]}


def _pdf() -> bytes:
    from PIL import Image
    buf = io.BytesIO(); Image.new("RGB", (200, 280), "white").save(buf, "PDF")
    return buf.getvalue()


def _client(fail):
    """fail: {"submit": [exc, ...], "status": [...], "results": [...]}, raised in order before the calls succeed."""
    calls = {"submit": 0, "status": 0, "results": 0}

    def handler(request: httpx.Request):
        kind = "submit" if request.url.path.endswith("/job/parse") else \
            "status" if request.url.path.endswith("/status") else "results"
        calls[kind] += 1
        queue = fail.get(kind, [])
        if queue:
            raise queue.pop(0)(f"simulated {kind}", request=request)
        if kind == "submit":
            return httpx.Response(201, json={"job_id": "j1", "status": "pending"})
        if kind == "status":
            return httpx.Response(200, json={"status": "completed"})
        return httpx.Response(200, json=RESULTS)
    return httpx.Client(transport=httpx.MockTransport(handler)), calls


def _parse(client):
    return sarvam_parse.parse_pdf(_pdf(), filename="scan.pdf", api_key="k", client=client, poll_s=0)


def test_a_blip_on_submit_is_tried_once_more():
    client, calls = _client({"submit": [httpx.ConnectError]})
    assert _parse(client)["pages"] == [(1, "Monthly rent is Rs 48,000.")]
    assert calls["submit"] == 2


def test_a_read_timeout_after_submitting_is_not_retried():
    """The job may exist already: sending again could charge twice."""
    client, calls = _client({"submit": [httpx.ReadTimeout]})
    with pytest.raises(sarvam_parse.ParseError):
        _parse(client)
    assert calls["submit"] == 1


@pytest.mark.parametrize("kind", ["status", "results"])
def test_a_blip_while_reading_is_tried_once_more(kind):
    client, calls = _client({kind: [httpx.ReadTimeout]})
    assert _parse(client)["pages"]
    assert calls[kind] == 2


def test_two_blips_in_a_row_still_fail_cleanly():
    client, calls = _client({"submit": [httpx.ConnectError, httpx.ConnectError]})
    with pytest.raises(sarvam_parse.ParseError, match="ConnectError"):
        _parse(client)
    assert calls["submit"] == 2

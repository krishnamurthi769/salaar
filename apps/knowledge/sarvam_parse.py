"""Item 8 (SIGN-46, CC_FINISH_SPEC.md 2): read a scanned PDF with Sarvam Document AI "Parse".

The job API (docs.sarvam.ai, Document Intelligence): POST /doc-ai/v1/job/parse (multipart: file, language,
output_format) creates and starts a job; GET /doc-ai/v1/job/{id}/status until a terminal state; GET
/doc-ai/v1/job/{id}/results for per-page blocks. Sarvam bills ₹0.50 per page; SALAAR pays (founders' token billing is
unchanged), so at most SARVAM_PARSE_MAX_PAGES pages are sent per file. No text of the document is logged.
"""
from __future__ import annotations

import io
import json
import logging
import time

logger = logging.getLogger("salaar.ocr")

BASE = "https://api.sarvam.ai"
TERMINAL = {"completed", "partially_completed", "failed", "rejected"}


class ParseError(RuntimeError):
    pass


def first_pages(data: bytes, max_pages: int) -> tuple[bytes, int, int]:
    """The PDF cut to its first `max_pages` pages. Returns (bytes, pages sent, pages in the file)."""
    from pypdf import PdfReader, PdfWriter
    reader = PdfReader(io.BytesIO(data))
    total = len(reader.pages)
    if total <= max_pages:
        return data, total, total
    writer = PdfWriter()
    for page in reader.pages[:max_pages]:
        writer.add_page(page)
    out = io.BytesIO(); writer.write(out)
    return out.getvalue(), max_pages, total


def _pages_from_results(payload) -> list[tuple[int, str]]:
    """Per-page text from the results JSON: documents[].pages[] with page_num and blocks[] (text, reading_order)."""
    found: list[tuple[int, str]] = []

    def visit(node):
        if isinstance(node, dict):
            pages = node.get("pages")
            if isinstance(pages, list) and pages and all(isinstance(p, dict) for p in pages):
                for i, page in enumerate(pages, 1):
                    num = page.get("page_num") or page.get("page_number") or page.get("page") or i
                    blocks = page.get("blocks") or []
                    if blocks:
                        blocks = sorted(blocks, key=lambda b: (b.get("reading_order") is None, b.get("reading_order") or 0))
                        text = "\n".join(str(b.get("text") or "").strip() for b in blocks if str(b.get("text") or "").strip())
                    else:
                        text = str(page.get("text") or page.get("markdown") or page.get("content") or "").strip()
                    found.append((int(num), text))
                return
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    visit(payload)
    return found


def parse_pdf(data: bytes, *, filename: str, api_key: str, language: str = "en-IN", max_pages: int = 20,
              timeout_s: float = 120.0, poll_s: float = 3.0, client=None, dump=None) -> dict:
    """Read a scanned PDF. Returns {"pages": [(page_num, text), ...], "sent": n, "total": m}. Raises ParseError."""
    import httpx

    body, sent, total = first_pages(data, max_pages)
    headers = {"api-subscription-key": api_key}
    own = client is None
    client = client or httpx.Client(timeout=60.0)

    def _once_more(call, retry_on):
        # DEF-CC-065 (SIGN-49): one brief network blip used to fail the whole scan (Phase C, 2026-12-01: ConnectError
        # while the host was reachable seconds later). One more try, after a short pause; a second failure stands.
        try:
            return call()
        except retry_on as exc:
            logger.info("scan read retried", extra={"event": "ocr_parse_retry", "reason": type(exc).__name__})
            time.sleep(min(poll_s, 2.0))
            return call()

    try:
        # Submitting retries only when the request never reached Sarvam (no job exists, so nothing can be charged
        # twice); a read timeout after sending is not retried.
        res = _once_more(lambda: client.post(f"{BASE}/doc-ai/v1/job/parse", headers=headers,
                                             files={"file": (filename or "scan.pdf", body, "application/pdf")},
                                             data={"language": language, "output_format": "json"}),
                         (httpx.ConnectError, httpx.ConnectTimeout))
        if dump: dump("submit", res.status_code, res.text)
        if res.status_code >= 400:
            raise ParseError(f"submit {res.status_code}")
        job = res.json()
        job_id = job.get("job_id") or job.get("id")
        if not job_id:
            raise ParseError("no job id")
        state, started = str(job.get("status") or job.get("job_state") or "").lower(), time.monotonic()
        while state not in TERMINAL:
            if time.monotonic() - started > timeout_s:
                raise ParseError("timed out")
            time.sleep(poll_s)
            st = _once_more(lambda: client.get(f"{BASE}/doc-ai/v1/job/{job_id}/status", headers=headers),
                            httpx.TransportError)          # reading a status twice changes nothing
            if dump: dump("status", st.status_code, st.text)
            if st.status_code >= 400:
                raise ParseError(f"status {st.status_code}")
            info = st.json()
            state = str(info.get("status") or info.get("job_state") or info.get("state") or "").lower()
        if state not in {"completed", "partially_completed"}:
            raise ParseError(f"job {state}")
        rs = _once_more(lambda: client.get(f"{BASE}/doc-ai/v1/job/{job_id}/results", headers=headers),
                        httpx.TransportError)
        if dump: dump("results", rs.status_code, rs.text)
        if rs.status_code >= 400:
            raise ParseError(f"results {rs.status_code}")
        pages = _pages_from_results(rs.json())
        if not pages:
            raise ParseError("no pages in the results")
        logger.info("scan read", extra={"event": "ocr_parse", "pages_sent": sent, "pages_total": total,
                                         "pages_with_text": sum(1 for _, t in pages if len(t) >= 3), "state": state})
        return {"pages": pages, "sent": sent, "total": total}
    except (httpx.HTTPError, json.JSONDecodeError, ValueError) as exc:
        raise ParseError(type(exc).__name__) from exc
    finally:
        if own:
            client.close()

"""Print HTML to PDF with headless Chrome.

No new Python dependency: Chrome's own `--print-to-pdf` is enough, and it is the same
engine a person would use with Ctrl-P. That matters because Chrome **shapes Indic scripts
correctly** — ReportLab draws glyph by glyph and turns a Telugu plan into broken shapes.

Two rules:

- **Never block an export on a missing browser.** If no Chrome is found, the caller falls
  back to ReportLab and gets a Latin-only PDF rather than an error.
- **Never let a render hang.** Chrome is given a timeout and killed if it overruns, because
  a print job that never returns holds a worker forever.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger("salaar.export")

#: Where Chrome hides on each platform. Checked in order; the first that exists wins.
_CANDIDATES = (
    # our own images and most Linux servers
    "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/local/bin/chromium",
    "/usr/local/bin/chromium-headless-shell", "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    # macOS
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    # Windows, which is where this runs for the person building it
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)

#: An explicit override, for a deployment where Chrome lives somewhere unusual.
ENV_OVERRIDE = "SALAAR_CHROME"

TIMEOUT_SECONDS = 60


class BrowserUnavailable(RuntimeError):
    """No Chrome binary was found. The caller should fall back."""


class RenderFailed(RuntimeError):
    """Chrome ran but did not produce a PDF."""


def find_chrome() -> str | None:
    """The browser to print with, or None. Cached per process."""
    override = os.environ.get(ENV_OVERRIDE)
    if override and Path(override).exists():
        return override
    for candidate in _CANDIDATES:
        if Path(candidate).exists():
            return candidate
    for name in ("chromium", "chromium-browser", "google-chrome", "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    return None


def available() -> bool:
    return find_chrome() is not None


def render(html: str, *, timeout: int = TIMEOUT_SECONDS) -> bytes:
    """Print an HTML document to PDF bytes."""
    chrome = find_chrome()
    if chrome is None:
        raise BrowserUnavailable(
            "No Chrome or Chromium found. Set SALAAR_CHROME to its path, or install one."
        )

    with tempfile.TemporaryDirectory(prefix="salaar-print-") as workdir:
        source = Path(workdir) / "document.html"
        target = Path(workdir) / "document.pdf"
        source.write_text(html, encoding="utf-8")

        command = [
            chrome,
            "--headless",
            "--disable-gpu",
            "--no-sandbox",              # required in most containers
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-background-networking",
            "--virtual-time-budget=10000",   # let fonts settle before printing
            "--no-pdf-header-footer",
            f"--print-to-pdf={target}",
            source.as_uri(),
        ]
        try:
            result = subprocess.run(  # noqa: S603 - fixed argv, no shell
                command, capture_output=True, timeout=timeout, check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RenderFailed(f"Printing took longer than {timeout}s and was stopped.") from exc

        if not target.exists():
            detail = (result.stderr or b"").decode("utf-8", "replace").strip()[:300]
            raise RenderFailed(f"Chrome produced no PDF. {detail}")

        data = target.read_bytes()
        if not data.startswith(b"%PDF"):
            raise RenderFailed("Chrome produced a file that is not a PDF.")

        logger.info("printed", extra={
            "event": "export_print", "bytes": len(data), "browser": Path(chrome).name,
        })
        return data

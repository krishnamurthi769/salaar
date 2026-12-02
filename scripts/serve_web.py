"""Serve SALAAR's interface (the static `frontend/` folder) for local use.

UI-SERVE-01 (SIGN-49, owner 2026-12-02): `python -m http.server` sends no caching instructions, so after an update
Chrome kept some old files and fetched some new ones - a half-styled page (the owner's screenshot: the arch and the
peacock at full strength, unstyled controls). This server is the same thing with two differences:

- every response says `Cache-Control: no-cache`: the browser may keep a copy but must check it is current before use,
  so a page is never a mix of old and new files (an unchanged file still answers 304, so it stays fast);
- the content type of the interface's files is fixed, not read from the Windows registry, which can map `.css` or
  `.js` to a type the browser refuses to apply.

Standard library only: like before, the interface needs no virtual environment.

    python scripts/serve_web.py [port] [--directory frontend]
"""
from __future__ import annotations

import argparse
import functools
import http.server
import os
import sys

TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}


class Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, **TYPES}

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def make_server(port: int, directory: str, bind: str = "") -> http.server.ThreadingHTTPServer:
    handler = functools.partial(Handler, directory=directory)
    return http.server.ThreadingHTTPServer((bind, port), handler)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Serve SALAAR's interface without stale caching.")
    parser.add_argument("port", nargs="?", type=int, default=3000)
    parser.add_argument("--directory", "-d", default=os.getcwd())
    parser.add_argument("--bind", "-b", default="", help="address to bind (default: all, as http.server)")
    args = parser.parse_args(argv)
    server = make_server(args.port, args.directory, args.bind)
    print(f"Serving {os.path.abspath(args.directory)} on http://localhost:{args.port} (no stale caching)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main(sys.argv[1:])

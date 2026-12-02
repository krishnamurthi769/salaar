"""UI-SERVE-01 (SIGN-49, owner 2026-12-02): the interface's page server never lets a browser use a stale copy, and
always names the file types the browser needs to apply them. No network beyond localhost."""
import importlib.util
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("serve_web", ROOT / "scripts" / "serve_web.py")
serve_web = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serve_web)


def _serve():
    server = serve_web.make_server(0, str(ROOT / "frontend"), bind="127.0.0.1")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def test_every_file_must_be_checked_before_reuse_and_has_the_right_type():
    server, base = _serve()
    try:
        for path, kind in (("/index.html", "text/html"), ("/assets/app.css", "text/css"),
                           ("/assets/theme.css", "text/css"), ("/assets/ui.js", "text/javascript"),
                           ("/assets/chat.js", "text/javascript")):
            with urllib.request.urlopen(base + path) as response:
                assert response.status == 200, path
                assert response.headers["Cache-Control"] == "no-cache", path
                assert response.headers["Content-Type"].startswith(kind), (path, response.headers["Content-Type"])
    finally:
        server.shutdown()
        server.server_close()


def test_the_powershell_launchers_are_plain_ascii():
    """Windows PowerShell 5.1 reads a .ps1 without a byte-order mark as ANSI. A UTF-8 dash then ends with a curly-quote
    byte, which PowerShell takes as a string delimiter: run.ps1 (behind run.bat, 'the one you use every day') did not
    parse at all."""
    for name in ("run.ps1", "web.ps1", "start.ps1", "verify.ps1"):
        data = (ROOT / name).read_bytes()
        assert all(b < 128 for b in data), (name, [i for i, b in enumerate(data) if b >= 128][:3])


def test_every_launcher_uses_it():
    for name in ("web.ps1", "web.sh", "run.ps1", "run.sh"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "serve_web.py" in text, name
        assert "http.server" not in text, name

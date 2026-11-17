"""DEPLOY-03: the interface calls its own server in production, not each visitor's machine.

`frontend/assets/config.js` defaulted `apiBase` to `http://localhost:8000`, so on a real server every browser would
have called itself. The default is now the same origin (nginx proxies `/v1/`), and localhost only when the page
itself is served from this machine. An explicit `window.SALAAR_CONFIG.apiBase` still wins.

Runs config.js in Node with a stub `window`; skipped where Node is not installed.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
CONFIG_JS = REPO / "frontend" / "assets" / "config.js"
NODE = shutil.which("node")

RUNNER = r"""
const fs = require("fs"), vm = require("vm");
const [file, protocol, hostname, preset] = process.argv.slice(1);
const window = { location: { protocol, hostname } };
if (preset !== "none") window.SALAAR_CONFIG = { apiBase: preset };
vm.runInNewContext(fs.readFileSync(file, "utf8"), { window });
process.stdout.write(JSON.stringify(window.SALAAR_CONFIG.apiBase));
"""


def api_base(protocol: str, hostname: str, preset: str = "none") -> str:
    result = subprocess.run([NODE, "-e", RUNNER, str(CONFIG_JS), protocol, hostname, preset],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


pytestmark = pytest.mark.skipif(NODE is None, reason="Node is not installed")


@pytest.mark.parametrize("hostname", ["staging.example.com", "salaar.in", "203.0.113.7"])
def test_a_deployed_page_calls_its_own_origin(hostname):
    assert api_base("https:", hostname) == ""


@pytest.mark.parametrize("protocol,hostname", [("http:", "localhost"), ("http:", "127.0.0.1"),
                                               ("http:", "[::1]"), ("file:", "")])
def test_a_page_served_from_this_machine_calls_the_local_api(protocol, hostname):
    assert api_base(protocol, hostname) == "http://localhost:8000"


def test_an_explicit_api_base_still_wins():
    assert api_base("https:", "staging.example.com", "https://api.example.com") == "https://api.example.com"
    assert api_base("http:", "localhost", "") == ""

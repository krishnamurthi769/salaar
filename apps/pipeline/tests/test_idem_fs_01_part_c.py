"""IDEM-FS-01 Part C (owner-approved 2026-11-18, SIGN-18/19): no silent fallback in production, and proof on staging.

Before: the guard pinged Redis once, at import; if that failed it used the filesystem for the life of the process,
logged nothing and never retried, and nothing outside could tell. The production compose gave the API no REDIS_URL
and did not wait for Redis. The owner: "if Redis is unreachable in production, every retry after a minute costs Salaar
a second model call and creates a duplicate conversation, and nothing would ever tell us."

Now: the guard reports its backend (`backend()`), logs it once per change, logs `idempotency_backend_fallback` as an
error once per process when DEBUG is off, and retries Redis at most every 30 s. `/v1/ready` carries
`"idempotency": "redis" | "filesystem"`; `deploy/scripts/smoke.sh` fails unless it reads `redis`; the production
compose points `api`, `worker` and `beat` at the `redis` service and starts `api` after it.
"""
from __future__ import annotations

import json
import logging
import shutil
import subprocess
import threading
import time as real_time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import yaml

import apps.pipeline.idempotency as idem
from apps.pipeline.idempotency import DistributedIdempotencyGuard

DEPLOY = Path(__file__).resolve().parents[3] / "deploy"


class Clock:
    def __init__(self):
        self.offset = 0.0

    def time(self):
        return real_time.time() + self.offset


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(idem, "time", c)
    return c


class StubRedis:
    def __init__(self):
        self.store = {}

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.store:
            return False
        self.store[key] = value.encode() if isinstance(value, str) else value
        return True

    def get(self, key):
        return self.store.get(key)

    def delete(self, key):
        self.store.pop(key, None)


def _fs_guard(tmp_path, monkeypatch, *, connect=None):
    """A guard that starts without Redis; `connect` is what a reconnect attempt returns."""
    calls = {"n": -1}           # the attempt made while constructing is not a retry

    def fake_init(self):
        calls["n"] += 1
        return connect if calls["n"] > 0 else None

    monkeypatch.setattr(DistributedIdempotencyGuard, "_init_redis", fake_init)
    guard = DistributedIdempotencyGuard(storage_dir=str(tmp_path))
    return guard, calls


def _events(caplog, name):
    return [r for r in caplog.records if getattr(r, "event", None) == name]


# --------------------------------------------------------------------------- the guard reports and logs its backend
def test_the_guard_reports_its_backend(tmp_path, monkeypatch, clock):
    guard, _ = _fs_guard(tmp_path, monkeypatch)
    assert guard.backend() == "filesystem"
    guard.redis_client = StubRedis()
    assert guard.backend() == "redis"


def test_the_fallback_is_an_error_logged_once_per_process_when_debug_is_off(tmp_path, monkeypatch, clock, caplog,
                                                                           settings):
    settings.DEBUG = False
    caplog.set_level(logging.INFO, logger="salaar.idempotency")
    guard, _ = _fs_guard(tmp_path, monkeypatch)
    for i in range(3):
        guard.acquire(f"k{i}", {"p": i})
    fallback = _events(caplog, "idempotency_backend_fallback")
    assert len(fallback) == 1 and fallback[0].levelno == logging.ERROR
    chosen = _events(caplog, "idempotency_backend")
    assert [r.backend for r in chosen] == ["filesystem"]


def test_no_fallback_error_in_development(tmp_path, monkeypatch, clock, caplog, settings):
    settings.DEBUG = True
    caplog.set_level(logging.INFO, logger="salaar.idempotency")
    guard, _ = _fs_guard(tmp_path, monkeypatch)
    guard.acquire("k", {"p": 1})
    assert not _events(caplog, "idempotency_backend_fallback")
    assert [r.backend for r in _events(caplog, "idempotency_backend")] == ["filesystem"]


def test_redis_is_retried_at_most_every_30_seconds(tmp_path, monkeypatch, clock, caplog):
    caplog.set_level(logging.INFO, logger="salaar.idempotency")
    stub = StubRedis()
    guard, calls = _fs_guard(tmp_path, monkeypatch, connect=stub)
    guard.acquire("a", {"p": 1})
    clock.offset = 10
    guard.acquire("b", {"p": 1})
    assert calls["n"] == 0 and guard.backend() == "filesystem"
    clock.offset = 31
    assert guard.backend() == "redis" and calls["n"] == 1
    guard.acquire("c", {"p": 1})
    assert b"" != stub.get("idemp:c")                       # the request went to Redis
    assert [r.backend for r in _events(caplog, "idempotency_backend")] == ["filesystem", "redis"]


def test_a_failed_reconnect_waits_another_30_seconds(tmp_path, monkeypatch, clock):
    guard, calls = _fs_guard(tmp_path, monkeypatch, connect=None)
    clock.offset = 31
    guard.backend()
    clock.offset = 40
    guard.backend()
    assert calls["n"] == 1
    clock.offset = 62
    guard.backend()
    assert calls["n"] == 2


# --------------------------------------------------------------------------- /v1/ready says which backend
@pytest.mark.django_db
def test_ready_reports_the_idempotency_backend(client, monkeypatch):
    monkeypatch.setattr(idem.idempotency_guard, "redis_client", None)
    monkeypatch.setattr(idem.idempotency_guard, "redis_retry_seconds", None)
    body = client.get("/v1/ready").json()
    assert body["idempotency"] == "filesystem"
    monkeypatch.setattr(idem.idempotency_guard, "redis_client", StubRedis())
    assert client.get("/v1/ready").json()["idempotency"] == "redis"


# --------------------------------------------------------------------------- the production compose
def test_production_points_the_api_and_celery_at_the_redis_service():
    services = yaml.safe_load((DEPLOY / "docker-compose.prod.yml").read_text())["services"]
    for name in ("api", "worker", "beat"):
        assert services[name]["environment"]["REDIS_URL"] == "redis://redis:6379/0", name
    depends = services["api"]["depends_on"]
    assert "redis" in depends and depends["redis"]["condition"] == "service_healthy"
    assert services["redis"]["healthcheck"]["test"]


# --------------------------------------------------------------------------- smoke.sh refuses the fallback
def _serve(ready_backend: str):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            codes = {"/v1/health": 200, "/v1/ready": 200, "/v1/billing/plans": 200, "/v1/chat": 405,
                     "/v1/metrics": 401}
            code = codes.get(self.path, 404)
            body = (json.dumps({"status": "ready", "database": "up", "cache": "up", "idempotency": ready_backend})
                    if self.path == "/v1/ready" else "{}")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _smoke(base):
    bash = shutil.which("bash")
    if not bash or not shutil.which("curl"):
        pytest.skip("bash and curl are needed to run smoke.sh")
    script = (DEPLOY / "scripts" / "smoke.sh").as_posix()
    return subprocess.run([bash, script, base], capture_output=True, text=True, timeout=60)


@pytest.mark.parametrize("backend, passes", [("redis", True), ("filesystem", False)])
def test_smoke_fails_unless_the_api_is_on_redis(backend, passes):
    server = _serve(backend)
    try:
        result = _smoke(f"http://127.0.0.1:{server.server_address[1]}")
    finally:
        server.shutdown()
    assert (result.returncode == 0) is passes, result.stdout + result.stderr
    if not passes:
        assert "idempotency" in (result.stdout + result.stderr)

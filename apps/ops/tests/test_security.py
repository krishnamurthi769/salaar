"""The security gate: `check --deploy` must be clean, and the headers must be set."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]

PROD_ENV = {
    "DJANGO_SETTINGS_MODULE": "config.settings.prod",
    "DJANGO_SECRET_KEY": "k7Qm2xR9vLp4Tz8bNc3Wd6Yf1Jh5Gs0Ae2Ui4Oo6Pq8Sr1Tv3Wx5Yz7Bc9Df1Gh",
    "DJANGO_DEBUG": "false",
    "DJANGO_ALLOWED_HOSTS": "salaar.example.com",
    "DATABASE_URL": "postgres://user:pass@db:5432/salaar",
    "SARVAM_API_KEY": "test-key",
    "RAZORPAY_KEY_ID": "rzp_test",
    "RAZORPAY_KEY_SECRET": "secret",
    "RAZORPAY_WEBHOOK_SECRET": "whsec",
    "REDIS_URL": "redis://localhost:6379/0",
    # PROD-EMBED-01: production refuses the fake embedder.
    "EMBEDDING_PROVIDER": "openai",
    "OPENAI_API_KEY": "synthetic-embeddings-key",
}


def test_the_production_deploy_check_is_clean():
    """A real gate, not a vibe: Django's own deployment checks must pass with no warnings."""
    env = {**os.environ, **PROD_ENV}
    env.pop("DJANGO_SETTINGS_MODULE_TEST", None)
    result = subprocess.run(
        [sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "WARNINGS" not in result.stdout.upper()


def test_production_refuses_to_boot_without_secrets():
    env = {**os.environ, **PROD_ENV}
    env["DJANGO_SECRET_KEY"] = "insecure-dev-key-change-me"
    result = subprocess.run(
        [sys.executable, "manage.py", "check", "--settings=config.settings.prod"],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY" in (result.stdout + result.stderr)


def test_production_refuses_to_boot_without_a_payment_secret():
    env = {**os.environ, **PROD_ENV}
    env["RAZORPAY_WEBHOOK_SECRET"] = ""
    result = subprocess.run(
        [sys.executable, "manage.py", "check", "--settings=config.settings.prod"],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode != 0
    assert "RAZORPAY_WEBHOOK_SECRET" in (result.stdout + result.stderr)


@pytest.mark.django_db
def test_no_secret_is_echoed_in_an_error_body(api_client):
    """Error bodies carry a code and a trace id, never internals."""
    response = api_client.get("/v1/usage")
    assert response.status_code == 401
    body = response.json()
    assert set(body) == {"code", "message", "retryable", "trace_id"}
    assert "SECRET" not in str(body).upper()


@pytest.mark.django_db
def test_a_webhook_without_a_signature_is_rejected(api_client):
    response = api_client.post("/v1/webhooks/razorpay", data=b"{}",
                               content_type="application/json")
    assert response.status_code == 401

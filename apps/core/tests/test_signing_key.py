"""D-05: a publicly known signing key must not be able to start the application.

Settings load in a clean child process with `.env` loading turned off and only the
synthetic values below in its environment. The real `.env` is never read here.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]

VALID_KEY = "synthetic" + "-valid-key-for-tests-" + "x7Q2mP9vL4tZ8bNc3Wd6Yf1Jh5Gs0Ae2"
SENTINEL = "SENTINELVALUE9431"

#: Boots a settings module, ignoring .env, and proves which key it ended up with.
LOADER = """
import environ, importlib, os, sys
environ.Env.read_env = lambda *args, **kwargs: None
settings = importlib.import_module(sys.argv[1])
same = settings.SECRET_KEY == os.environ.get("DJANGO_SECRET_KEY")
print("LOADED", "KEY_FROM_ENV" if same else "KEY_NOT_FROM_ENV")
"""

PRODUCTION = {
    "DJANGO_ALLOWED_HOSTS": "salaar.example.com",
    "DATABASE_URL": "postgres://user:pass@db:5432/salaar",
    "SARVAM_API_KEY": "synthetic-provider-key",
    "RAZORPAY_KEY_ID": "rzp_test",
    "RAZORPAY_KEY_SECRET": "synthetic",
    "RAZORPAY_WEBHOOK_SECRET": "synthetic",
    # PROD-EMBED-01: production refuses the fake embedder.
    "EMBEDDING_PROVIDER": "openai",
    "OPENAI_API_KEY": "synthetic-embeddings-key",
}


def load(module: str, key: str | None, extra: dict | None = None):
    env = {name: os.environ[name] for name in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME")
           if name in os.environ}
    env.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(REPO)}, **(extra or {}))
    if key is not None:
        env["DJANGO_SECRET_KEY"] = key
    return subprocess.run([sys.executable, "-W", "ignore", "-c", LOADER, module], cwd=REPO, env=env,
                          capture_output=True, text=True, timeout=120)


def assert_refused(result, reason: str):
    """Refused by the guard itself, not by some unrelated startup failure."""
    assert result.returncode != 0
    assert "ImproperlyConfigured" in result.stderr
    assert "DJANGO_SECRET_KEY" in result.stderr
    assert reason in result.stderr


def example_key() -> str:
    text = (REPO / ".env.example").read_text(encoding="utf-8")
    return re.search(r"(?m)^DJANGO_SECRET_KEY=(.*)$", text).group(1).strip()


class TestProduction:
    def test_a_valid_key_is_accepted(self):
        result = load("config.settings.prod", VALID_KEY, PRODUCTION)
        assert result.returncode == 0, result.stderr
        assert "LOADED KEY_FROM_ENV" in result.stdout

    def test_a_missing_key_is_rejected(self):
        result = load("config.settings.prod", None, PRODUCTION)
        assert_refused(result, "unset or still a known placeholder")

    @pytest.mark.parametrize("key", ["", "   ", '""'])
    def test_an_empty_key_is_rejected(self, key):
        result = load("config.settings.prod", key, PRODUCTION)
        assert_refused(result, "is empty")

    @pytest.mark.parametrize("key", [
        "replace-this-with-a-long-random-string1",
        "REPLACE_ME",
        "change-me-please",
        "your-secret-key-here",
        "<generate-a-key>",
        "insecure-development-key-do-not-use-in-production",
        "django-insecure-" + "a" * 2 + "bcdefghijklmnopqrstuvwxyz0123456789abcdefghijklmnop",
        '"REPLACE_ME"',
        '" replace-me"',
        "changethisvalue-" + VALID_KEY,
        "yoursecretkey-" + VALID_KEY,
        "your secret key goes here and it can be long " + VALID_KEY,
    ])
    def test_known_placeholders_are_rejected(self, key):
        result = load("config.settings.prod", key, PRODUCTION)
        assert_refused(result, "placeholder")

    def test_the_committed_template_value_is_rejected(self):
        result = load("config.settings.prod", example_key(), PRODUCTION)
        assert_refused(result, "placeholder")

    @pytest.mark.parametrize("key", [
        "secret",
        "ci-only-" + "secret",
        "test-key-not-a-" + "secret",
        "x" * 80,
        "ab" * 40,
        "Abcdefgh1234567890" * 2,
    ])
    def test_weak_or_ci_keys_are_rejected_in_production(self, key):
        result = load("config.settings.prod", key, PRODUCTION)
        assert result.returncode != 0
        assert "ImproperlyConfigured" in result.stderr
        assert ("too weak" in result.stderr) or ("CI or test key" in result.stderr)

    def test_a_long_ci_key_is_rejected_in_production(self):
        result = load("config.settings.prod", "ci-not-a-real-" + "k" + "ey-" + VALID_KEY, PRODUCTION)
        assert result.returncode != 0
        assert "CI or test key" in result.stderr

    def test_a_key_that_merely_starts_with_a_common_word_is_accepted(self):
        """A generated key can begin `your` or `change`, and must not fail at random."""
        for key in ("your" + VALID_KEY, "Change" + VALID_KEY, "CI-" + VALID_KEY):
            assert load("config.settings.prod", key, PRODUCTION).returncode == 0


class TestDevelopment:
    def test_a_valid_local_key_works(self):
        result = load("config.settings.dev", VALID_KEY)
        assert result.returncode == 0, result.stderr
        assert "LOADED KEY_FROM_ENV" in result.stdout

    def test_a_short_ci_style_key_still_works(self):
        """Development accepts the throwaway CI key that production refuses."""
        result = load("config.settings.dev", "ci-only-" + "secret")
        assert result.returncode == 0, result.stderr

    @pytest.mark.parametrize("key", [None, "", "replace-me"])
    def test_a_missing_or_placeholder_key_gives_a_clear_error(self, key):
        result = load("config.settings.dev", key)
        assert result.returncode != 0
        assert "DJANGO_SECRET_KEY" in result.stderr
        assert "token_urlsafe" in result.stderr


class TestKeysStayOutOfMessages:
    def test_the_rejected_key_is_not_in_the_exception(self):
        from django.core.exceptions import ImproperlyConfigured

        from config.settings.signing_key import require_safe_signing_key

        with pytest.raises(ImproperlyConfigured) as caught:
            require_safe_signing_key(f"replace-{SENTINEL}", environment="production")
        assert SENTINEL not in str(caught.value)

    def test_the_rejected_key_is_not_in_startup_output(self):
        result = load("config.settings.prod", f"replace-{SENTINEL}", PRODUCTION)
        assert result.returncode != 0
        assert SENTINEL not in result.stdout + result.stderr

    def test_an_accepted_key_is_not_printed_at_startup(self):
        result = load("config.settings.prod", VALID_KEY, PRODUCTION)
        assert VALID_KEY not in result.stdout + result.stderr


class TestTemplateAndSetup:
    def test_the_template_value_is_a_marked_placeholder(self):
        from config.settings.signing_key import signing_key_problem

        value = example_key()
        assert value.lower().startswith("replace")
        assert signing_key_problem(value) is not None

    def test_a_real_looking_key_is_not_called_a_placeholder(self):
        from config.settings.signing_key import signing_key_problem

        assert signing_key_problem(VALID_KEY) is None
        assert signing_key_problem(VALID_KEY, production=True) is None

    def test_no_key_at_all_is_reported(self):
        from config.settings.signing_key import signing_key_problem

        assert signing_key_problem(None) == "is not set"

    @pytest.mark.parametrize("script", ["start.ps1", "start.sh"])
    def test_first_run_setup_generates_a_unique_key(self, script):
        """The root cause: setup copied the template's public placeholder into .env."""
        text = (REPO / script).read_text(encoding="utf-8")
        assert "token_urlsafe" in text
        assert "DJANGO_SECRET_KEY=" in text

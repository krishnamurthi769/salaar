"""PROD-EMBED-01 (spec v0.2): production refuses to start on the fake embedder.

A production server on fake vectors runs Knowledge Base search that silently finds nothing, with every health check
green. Production settings now refuse that, as they refuse a missing model key, and preflight no longer recommends
the fake embedder anywhere. Development and test keep the fake embedder as their default.

Settings load in a clean child process with `.env` loading turned off; every value is synthetic.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.test import override_settings

REPO = Path(__file__).resolve().parents[3]

LOADER = """
import environ, importlib, sys
environ.Env.read_env = lambda *args, **kwargs: None
settings = importlib.import_module(sys.argv[1])
print("LOADED", settings.EMBEDDING_PROVIDER)
"""

PRODUCTION = {
    "DJANGO_SECRET_KEY": "synthetic" + "-valid-key-for-tests-" + "x7Q2mP9vL4tZ8bNc3Wd6Yf1Jh5Gs0Ae2",
    "DJANGO_ALLOWED_HOSTS": "salaar.example.com",
    "DATABASE_URL": "postgres://user:pass@db:5432/salaar",
    "SARVAM_API_KEY": "synthetic-provider-key",
    "RAZORPAY_KEY_ID": "rzp_test",
    "RAZORPAY_KEY_SECRET": "synthetic",
    "RAZORPAY_WEBHOOK_SECRET": "synthetic",
}


def load(module: str, extra: dict):
    env = {name: os.environ[name] for name in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME") if name in os.environ}
    env.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(REPO)}, **extra)
    return subprocess.run([sys.executable, "-W", "ignore", "-c", LOADER, module], cwd=REPO, env=env,
                          capture_output=True, text=True, timeout=120)


def assert_refused_for_embeddings(result):
    """Refused by the embeddings guard itself, not by some unrelated startup failure."""
    assert result.returncode != 0, result.stdout
    assert "ImproperlyConfigured" in result.stderr
    assert "EMBEDDING_PROVIDER" in result.stderr
    assert "EMBEDDING_PROVIDER=fake" not in result.stderr


class TestProductionSettings:
    def test_the_default_fake_embedder_is_refused(self):
        assert_refused_for_embeddings(load("config.settings.prod", PRODUCTION))

    def test_an_explicit_fake_embedder_is_refused(self):
        assert_refused_for_embeddings(load("config.settings.prod", {**PRODUCTION, "EMBEDDING_PROVIDER": "fake"}))

    @pytest.mark.parametrize("provider", ["sarvam", "anthropic"])
    def test_a_provider_with_no_embeddings_api_is_refused(self, provider):
        result = load("config.settings.prod", {**PRODUCTION, "EMBEDDING_PROVIDER": provider,
                                               "ANTHROPIC_API_KEY": "synthetic"})
        assert_refused_for_embeddings(result)

    def test_a_real_provider_without_its_key_is_refused(self):
        assert_refused_for_embeddings(load("config.settings.prod", {**PRODUCTION, "EMBEDDING_PROVIDER": "openai"}))

    def test_the_vision_key_does_not_count_as_an_embeddings_key(self):
        result = load("config.settings.prod", {**PRODUCTION, "EMBEDDING_PROVIDER": "openai",
                                               "OPENAI_VISION_API_KEY": "synthetic-vision"})
        assert_refused_for_embeddings(result)

    def test_a_real_provider_with_its_key_starts(self):
        result = load("config.settings.prod", {**PRODUCTION, "EMBEDDING_PROVIDER": "openai",
                                               "OPENAI_API_KEY": "synthetic-embeddings-key"})
        assert result.returncode == 0, result.stderr
        assert "LOADED openai" in result.stdout

    @pytest.mark.parametrize("module", ["config.settings.dev", "config.settings.test"])
    def test_development_and_test_still_default_to_the_fake_embedder(self, module):
        result = load(module, {"DJANGO_SECRET_KEY": PRODUCTION["DJANGO_SECRET_KEY"]})
        assert result.returncode == 0, result.stderr
        assert "LOADED fake" in result.stdout


class TestPreflight:
    def _check(self):
        from apps.ops.preflight import _check_embedder
        return _check_embedder()

    @override_settings(DEBUG=False, EMBEDDING_PROVIDER="fake")
    def test_fake_fails_when_debug_is_off(self):
        check = self._check()
        assert not check.ok
        assert "EMBEDDING_PROVIDER=fake" not in check.detail

    @override_settings(DEBUG=True, EMBEDDING_PROVIDER="fake")
    def test_fake_passes_in_development(self):
        assert self._check().ok

    @override_settings(DEBUG=False, EMBEDDING_PROVIDER="sarvam")
    def test_a_chat_only_provider_fails_without_recommending_fake(self):
        check = self._check()
        assert not check.ok
        assert "EMBEDDING_PROVIDER=fake" not in check.detail
        assert "openai" in check.detail.lower()

    @override_settings(DEBUG=False, EMBEDDING_PROVIDER="openai", LLM_ALLOW_FAKE_FALLBACK=True)
    def test_a_silent_fallback_to_the_fake_embedder_fails_when_debug_is_off(self, settings):
        settings.LLM_PROVIDERS = {**settings.LLM_PROVIDERS,
                                  "openai": {**settings.LLM_PROVIDERS.get("openai", {}), "api_key": ""}}
        check = self._check()
        assert not check.ok


@override_settings(EMBEDDING_PROVIDER="sarvam")
def test_get_embedder_no_longer_recommends_the_fake_embedder():
    from apps.knowledge.embeddings import get_embedder
    from apps.llm.errors import ProviderUnavailable

    with pytest.raises(ProviderUnavailable) as raised:
        get_embedder()
    assert "EMBEDDING_PROVIDER=fake" not in str(raised.value)


def test_production_refuses_every_provider_that_has_no_embeddings_api():
    """prod.py keeps its own copy of the list (settings cannot import apps); the parametrized cases cover it all."""
    from apps.knowledge.embeddings import NO_EMBEDDINGS_API

    assert NO_EMBEDDINGS_API == {"sarvam", "anthropic"}
    assert "_NO_EMBEDDINGS_API = {\"sarvam\", \"anthropic\"}" in (REPO / "config/settings/prod.py").read_text("utf-8")

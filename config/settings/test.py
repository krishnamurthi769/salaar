"""Settings used by the test suite. Fast, self-contained, no external services."""
import os
import tempfile

from .base import *  # noqa: F403

DEBUG = False
SECRET_KEY = "test-key-not-a-secret"

# Never write uploads into the real media/ directory during tests (D-39). A shared
# temp directory keeps runs isolated from the working tree without accumulating a new
# folder on every settings import; Django creates it on first write.
MEDIA_ROOT = os.path.join(tempfile.gettempdir(), "salaar-test-media")
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # speed only
CELERY_TASK_ALWAYS_EAGER = True
# Generous throttles so functional tests are not rate-limited.
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"] = {"anon": "10000/min", "user": "10000/min"}  # noqa: F405

# The suite serves feeds from a local port, which the SSRF guard blocks by design.
SOURCE_FETCH_ALLOW_PRIVATE = True

# SQLite refuses concurrent writers, and a test that races is a test that flakes.
# The parallel path is exercised by postgres_test.py, which can take it.
AGENTS_MAX_CONCURRENCY = 1

# In tests, never call external LLM providers by default.
LLM_DEFAULT_PROVIDER = "fake"
LLM_ALLOW_FAKE_FALLBACK = True
LLM_TIERS = {
    "fast": {"provider": "fake", "model": "fake-fast"},
    "strong": {"provider": "fake", "model": "fake-strong"},
}
LLM_PROVIDER_PREFERENCE = ["fake"]
EMBEDDING_PROVIDER = "fake"

# Ensure providers in tests have empty api_key so tests never hit real APIs
SARVAM_API_KEY = ""
OPENAI_API_KEY = ""
ANTHROPIC_API_KEY = ""
for _provider in ("sarvam", "openai", "anthropic"):
    if _provider in LLM_PROVIDERS:
        LLM_PROVIDERS[_provider] = {**LLM_PROVIDERS[_provider], "api_key": ""}


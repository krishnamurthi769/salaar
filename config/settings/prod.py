"""Production settings. Fails fast if a required secret or host is missing."""
from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import SECRET_KEY, env
from .signing_key import require_safe_signing_key

DEBUG = False

if not env("DATABASE_URL"):
    raise ImproperlyConfigured("DATABASE_URL must be set in production (PostgreSQL).")
require_safe_signing_key(SECRET_KEY, environment="production")
if not env("DJANGO_ALLOWED_HOSTS"):
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS must be set in production.")

# Transport / cookie hardening
SECURE_SSL_REDIRECT = True
SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"

# A production deployment must not silently answer from the fake provider.
LLM_ALLOW_FAKE_FALLBACK = False
if not any(
    cfg.get("api_key") for name, cfg in LLM_PROVIDERS.items() if cfg.get("kind") != "fake"
):
    raise ImproperlyConfigured(
        "At least one real LLM provider (Sarvam, OpenAI or Anthropic) must have an API key."
    )

# PROD-EMBED-01: Knowledge Base search on fake vectors finds nothing, silently, with every
# health check green. Production takes only a real embeddings provider with its own key.
# Sarvam and Anthropic serve chat but no embeddings (apps.knowledge.embeddings.NO_EMBEDDINGS_API).
# OPENAI_VISION_API_KEY is never an embeddings key.
_NO_EMBEDDINGS_API = {"sarvam", "anthropic"}
_embedding_config = LLM_PROVIDERS.get(EMBEDDING_PROVIDER) or {}  # noqa: F405
if (
    EMBEDDING_PROVIDER in _NO_EMBEDDINGS_API  # noqa: F405
    or _embedding_config.get("kind", EMBEDDING_PROVIDER) == "fake"  # noqa: F405
    or not str(_embedding_config.get("api_key") or "").strip()
):
    raise ImproperlyConfigured(
        f"EMBEDDING_PROVIDER is {EMBEDDING_PROVIDER!r}. Production needs a real embeddings "  # noqa: F405
        "provider with its API key: EMBEDDING_PROVIDER=openai and an embeddings-only OPENAI_API_KEY."
    )

# Money must not move through a development gateway, and a webhook we cannot
# verify is a webhook we must not trust.
if PAYMENT_GATEWAY == "razorpay":  # noqa: F405
    if not (RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET):  # noqa: F405
        raise ImproperlyConfigured("RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET are required.")
    if not RAZORPAY_WEBHOOK_SECRET:  # noqa: F405
        raise ImproperlyConfigured("RAZORPAY_WEBHOOK_SECRET is required in production.")

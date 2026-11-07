"""Production settings. Fails fast if a required secret or host is missing."""
from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F403
from .base import env

DEBUG = False

if not env("DATABASE_URL"):
    raise ImproperlyConfigured("DATABASE_URL must be set in production (PostgreSQL).")
if SECRET_KEY.startswith("insecure-"):  # noqa: F405
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set to a real secret in production.")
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

# Money must not move through a development gateway, and a webhook we cannot
# verify is a webhook we must not trust.
if PAYMENT_GATEWAY == "razorpay":  # noqa: F405
    if not (RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET):  # noqa: F405
        raise ImproperlyConfigured("RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET are required.")
    if not RAZORPAY_WEBHOOK_SECRET:  # noqa: F405
        raise ImproperlyConfigured("RAZORPAY_WEBHOOK_SECRET is required in production.")

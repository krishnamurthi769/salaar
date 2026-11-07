"""Decide whether a Django signing key may be used.

`DJANGO_SECRET_KEY` signs login tokens, so a publicly known or weak value lets anyone
forge a login. Production and development refuse a missing or placeholder key at startup,
and production also refuses a weak one. A key is never generated here: a key that changes
on restart would silently log everyone out.

Error messages name the setting and never contain its value.
"""
from __future__ import annotations

from django.core.exceptions import ImproperlyConfigured

#: Beginnings used only by template and development defaults, compared without case.
#: `deploy/scripts/scan_secrets.py` keeps its own copy so it can run without Django;
#: a test keeps the two in step.
PLACEHOLDER_PREFIXES = (
    "insecure-", "django-insecure-", "replace", "change-", "change_", "change ", "changeme",
    "changethis", "your-", "your_", "your ", "yoursecret", "example", "<",
)
#: Throwaway keys that CI and tests may use, but production must not. Specific enough that
#: a randomly generated key won't begin with one.
NON_PRODUCTION_PREFIXES = ("ci-only", "ci-not", "test-key")

#: Django's own deployment check uses these two thresholds.
PRODUCTION_MIN_LENGTH = 50
PRODUCTION_MIN_UNIQUE_CHARACTERS = 5

GENERATE_HINT = 'python -c "import secrets; print(secrets.token_urlsafe(64))"'


def signing_key_problem(value: str | None, *, production: bool = False) -> str | None:
    """Why this key must not be used, or None if it may be. Never includes the value."""
    if value is None:
        return "is not set"
    # Some launchers keep literal quotes from an env file, which must not hide a placeholder.
    cleaned = value.strip().strip("\"'").strip()
    if not cleaned:
        return "is empty"
    lowered = cleaned.lower()
    if lowered.startswith(PLACEHOLDER_PREFIXES):
        return "is unset or still a known placeholder"
    if production:
        if lowered.startswith(NON_PRODUCTION_PREFIXES):
            return "is a CI or test key"
        if (len(cleaned) < PRODUCTION_MIN_LENGTH
                or len(set(cleaned)) < PRODUCTION_MIN_UNIQUE_CHARACTERS):
            return (f"is too weak: production needs at least {PRODUCTION_MIN_LENGTH} characters "
                    f"and {PRODUCTION_MIN_UNIQUE_CHARACTERS} different characters")
    return None


def require_safe_signing_key(value: str | None, *, environment: str) -> None:
    """Stop startup if the key can't be trusted in this environment."""
    problem = signing_key_problem(value, production=environment == "production")
    if problem is not None:
        raise ImproperlyConfigured(
            f"DJANGO_SECRET_KEY {problem}. The {environment} environment needs its own "
            f"unique key. Generate one with: {GENERATE_HINT}"
        )

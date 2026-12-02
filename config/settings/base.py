"""Base settings shared by every environment.

Nothing here may contain a real secret. Secrets are read from the environment and
fail loudly in production if they are missing (see prod.py).
"""
from datetime import timedelta
from pathlib import Path

import environ
from celery.schedules import crontab

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env(
    DJANGO_DEBUG=(bool, False),
    DJANGO_ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    DJANGO_CSRF_TRUSTED_ORIGINS=(list, []),
    DATABASE_URL=(str, ""),
    REDIS_URL=(str, "redis://127.0.0.1:6379/0"),
    CELERY_BROKER_URL=(str, "redis://127.0.0.1:6379/1"),
    LOG_LEVEL=(str, "INFO"),
    ACCESS_TOKEN_LIFETIME_MINUTES=(int, 30),
    REFRESH_TOKEN_LIFETIME_DAYS=(int, 14),
    THROTTLE_ANON=(str, "20/min"),
    THROTTLE_USER=(str, "120/min"),
)
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("DJANGO_SECRET_KEY", default="insecure-development-key-do-not-use-in-production")
DEBUG = env("DJANGO_DEBUG")
ALLOWED_HOSTS = env("DJANGO_ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env("DJANGO_CSRF_TRUSTED_ORIGINS")

DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
]
THIRD_PARTY_APPS = [
    "corsheaders",
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
]
LOCAL_APPS = [
    "apps.core",
    "apps.accounts",
    "apps.organisations",
    "apps.missions",
    "apps.billing",
    "apps.conversations",
    "apps.agents",
    "apps.knowledge",
    "apps.routines",
    "apps.ops",
    "apps.llm",
    "apps.guardrails",
    "apps.pipeline",
]
INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "apps.core.middleware.CorrelationIdMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.core.middleware.RequestLoggingMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# --- database -------------------------------------------------------------
# PostgreSQL is the primary database. A local SQLite fallback exists purely for
# development convenience when DATABASE_URL is unset.
if env("DATABASE_URL"):
    DATABASES = {"default": env.db("DATABASE_URL")}
else:  # pragma: no cover - exercised only in local dev
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=60)

# --- auth -----------------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
     "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# --- DRF ------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_RENDERER_CLASSES": ("rest_framework.renderers.JSONRenderer",),
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.LimitOffsetPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_THROTTLE_CLASSES": (
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ),
    "DEFAULT_THROTTLE_RATES": {
        "anon": env("THROTTLE_ANON"),
        "user": env("THROTTLE_USER"),
    },
    "EXCEPTION_HANDLER": "apps.core.errors.exception_handler",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env("ACCESS_TOKEN_LIFETIME_MINUTES")),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env("REFRESH_TOKEN_LIFETIME_DAYS")),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "ALGORITHM": "HS256",
    "SIGNING_KEY": SECRET_KEY,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "sub",
}

# --- i18n / static --------------------------------------------------------
LANGUAGE_CODE = "en-in"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
# Files under MEDIA_ROOT are served only through signed, expiring links (see
# apps/core/signed_media.py); this is how long such a link stays valid.
MEDIA_URL_MAX_AGE = env.int("MEDIA_URL_MAX_AGE", default=7 * 24 * 3600)
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- celery / cache -------------------------------------------------------
CELERY_BROKER_URL = env("CELERY_BROKER_URL")
CELERY_RESULT_BACKEND = env("CELERY_BROKER_URL")
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_TIME_LIMIT = 60 * 10
CELERY_TASK_SOFT_TIME_LIMIT = 60 * 9

# --- logging --------------------------------------------------------------
LOG_LEVEL = env("LOG_LEVEL")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {"()": "apps.core.logging.JsonFormatter"},
        "plain": {"format": "%(levelname)s %(name)s %(message)s"},
    },
    "filters": {"correlation": {"()": "apps.core.logging.CorrelationIdFilter"}},
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "filters": ["correlation"],
        },
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
    "loggers": {
        "django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "salaar": {"handlers": ["console"], "level": LOG_LEVEL, "propagate": False},
    },
}


# --- Phase 2: LLM layer ---------------------------------------------------
LLM_DEFAULT_PROVIDER = env("LLM_DEFAULT_PROVIDER", default="fake")
LLM_REQUEST_TIMEOUT = env.int("LLM_REQUEST_TIMEOUT", default=30)
LLM_MAX_RETRIES = env.int("LLM_MAX_RETRIES", default=3)
LLM_ALLOW_FAKE_FALLBACK = env.bool("LLM_ALLOW_FAKE_FALLBACK", default=True)
LLM_PROVIDER_PREFERENCE = env.list(
    "LLM_PROVIDER_PREFERENCE", default=["sarvam", "openai", "anthropic", "fake"]
)

LLM_TIERS = {
    "fast": {
        "provider": env("LLM_FAST_PROVIDER", default="fake"),
        "model": env("LLM_FAST_MODEL", default="salaar-fast"),
    },
    "strong": {
        "provider": env("LLM_STRONG_PROVIDER", default="fake"),
        "model": env("LLM_STRONG_MODEL", default="salaar-strong"),
    },
}

# Base URLs and model names are configuration, not constants: verify them against
# each provider's current documentation before pointing production at them.
#: The model for a tier can be set globally or per provider. Provider-specific wins:
#:
#:   LLM_FAST_MODEL=sarvam-m            # every provider's fast tier
#:   SARVAM_STRONG_MODEL=sarvam-105b    # just Sarvam's strong tier
#:
#: These are configuration, not constants. Verify the names against each provider's
#: current documentation — a stale model name is a 404 at request time.
_FAST_DEFAULT = env("LLM_FAST_MODEL", default="")
_STRONG_DEFAULT = env("LLM_STRONG_MODEL", default="")

#: The placeholder provider's own model names. They are meaningless to a real provider,
#: and `.env.example` used to ship them as the active value of LLM_FAST_MODEL — which
#: then overrode every real provider's default. A value a real provider could never
#: accept is treated as unset rather than sent and rejected.
_PLACEHOLDER_MODELS = {"salaar-fast", "salaar-strong"}


def _global_or_none(value: str) -> str:
    return "" if value in _PLACEHOLDER_MODELS else value


def _models(prefix: str, *, fast: str, strong: str) -> dict[str, str]:
    return {
        "fast": env(f"{prefix}_FAST_MODEL",
                    default=_global_or_none(_FAST_DEFAULT) or fast),
        "strong": env(f"{prefix}_STRONG_MODEL",
                      default=_global_or_none(_STRONG_DEFAULT) or strong),
    }


LLM_PROVIDERS = {
    "fake": {"kind": "fake"},
    "sarvam": {
        "kind": "sarvam",
        "api_key": env("SARVAM_API_KEY", default=""),
        "base_url": env("SARVAM_BASE_URL", default="https://api.sarvam.ai/v1"),
        # sarvam-m was deprecated and is now rejected outright; 105B is the flagship.
        "models": _models("SARVAM", fast="sarvam-105b", strong="sarvam-105b"),
    },
    "openai": {
        "kind": "openai",
        "api_key": env("OPENAI_API_KEY", default=""),
        "base_url": env("OPENAI_BASE_URL", default="https://api.openai.com/v1"),
        "models": _models("OPENAI", fast="gpt-4o-mini", strong="gpt-4o"),
    },
    "anthropic": {
        "kind": "anthropic",
        "api_key": env("ANTHROPIC_API_KEY", default=""),
        "base_url": env("ANTHROPIC_BASE_URL", default="https://api.anthropic.com"),
        "models": _models("ANTHROPIC", fast="claude-3-5-haiku-latest",
                          strong="claude-3-5-sonnet-latest"),
    },
}

# --- Phase 06.3.2: Multimodal Vision Architecture -------------------------
# Multimodal Vision & Creative Execution (Phase 06.3.2 & 06.3.3)
REAL_VISION_PROVIDER = env("REAL_VISION_PROVIDER", default="")
VISION_PROVIDER = env("VISION_PROVIDER", default="sarvam")
VISION_MODEL = env("VISION_MODEL", default="sarvam-vision")
VISION_ALLOW_SIMULATED_TEST_PROVIDER = env.bool("VISION_ALLOW_SIMULATED_TEST_PROVIDER", default=False)
IMAGE_GENERATION_PROVIDER = env("IMAGE_GENERATION_PROVIDER", default="openai")
IMAGE_GENERATION_MODEL = env("IMAGE_GENERATION_MODEL", default="dall-e-3")
CREATIVE_ALLOW_SIMULATED_TEST_PROVIDER = env.bool("CREATIVE_ALLOW_SIMULATED_TEST_PROVIDER", default=False)

# --- Phase 2: guardrails and chat budgets ---------------------------------
GUARDRAIL_MAX_INPUT_CHARS = env.int("GUARDRAIL_MAX_INPUT_CHARS", default=6000)
GUARDRAIL_INJECTION_THRESHOLD = env.float("GUARDRAIL_INJECTION_THRESHOLD", default=0.5)
CHAT_DEFAULT_MAX_TOKENS = env.int("CHAT_DEFAULT_MAX_TOKENS", default=1024)
# DEF-CC-036 (SIGN-18): a TOKEN limit across the whole request - every specialist and the main reply, each with its
# output cap - checked before any paid call (it used to count words of the main reply, after the call). 64,000 fits
# a full team of seven with a 16-page document (~48,100 measured) with room for history.
CHAT_MAX_TOKENS_PER_REQUEST = env.int("CHAT_MAX_TOKENS_PER_REQUEST", default=64000)
# IDEM-FS-01 (SIGN-18): how long a running chat request holds its Idempotency-Key. Above gunicorn's 180 s request
# limit, so no live run loses its lock to a same-key retry. A finished request is replayed for 24 hours.
IDEMPOTENCY_IN_FLIGHT_TTL_SECONDS = env.int("IDEMPOTENCY_IN_FLIGHT_TTL_SECONDS", default=300)


# --- Phase 3: embeddings and retrieval ------------------------------------
EMBEDDING_PROVIDER = env("EMBEDDING_PROVIDER", default="fake")
EMBEDDING_MODEL = env("EMBEDDING_MODEL", default="text-embedding-3-small")
EMBEDDING_DIMENSIONS = env.int("EMBEDDING_DIMENSIONS", default=1536)
EMBEDDING_BATCH_SIZE = env.int("EMBEDDING_BATCH_SIZE", default=64)

KNOWLEDGE_CHUNK_MAX_CHARS = env.int("KNOWLEDGE_CHUNK_MAX_CHARS", default=900)
#: DEF-CC-024 (SIGN-06, SIGN-07): verify() checks an answer against every segment of attached documents up to
#: these sizes. Past them a document is checked against its retrieved segments, and the answer says so.
VERIFY_FULLTEXT_DOC_MAX_CHARS = env.int("VERIFY_FULLTEXT_DOC_MAX_CHARS", default=1_000_000)
VERIFY_FULLTEXT_TOTAL_MAX_CHARS = env.int("VERIFY_FULLTEXT_TOTAL_MAX_CHARS", default=2_000_000)
KNOWLEDGE_CHUNK_OVERLAP_CHARS = env.int("KNOWLEDGE_CHUNK_OVERLAP_CHARS", default=150)
KNOWLEDGE_TOP_K = env.int("KNOWLEDGE_TOP_K", default=8)
KNOWLEDGE_CANDIDATES = env.int("KNOWLEDGE_CANDIDATES", default=40)
KNOWLEDGE_FRESHNESS_DAYS = env.int("KNOWLEDGE_FRESHNESS_DAYS", default=365)


# --- Phase 4: agent workforce ---------------------------------------------
AGENTS_ENABLED = env.bool("AGENTS_ENABLED", default=True)
# A reasoning model spends tokens thinking before it answers, so a specialist
# needs room for both. 600 was fine for a plain model and far too small for these.
# --- speech to text -------------------------------------------------------
#: Sarvam's Saaras. Configurable because vendor model names change, and a hard-coded one
#: is a bug waiting to happen.
#: A knowledge source must be on the public internet. Tests that serve a feed from a
#: local port set this true; nothing else should.
SOURCE_FETCH_ALLOW_PRIVATE = env.bool("SOURCE_FETCH_ALLOW_PRIVATE", default=False)

# --- text to speech -------------------------------------------------------
#: Sarvam's Bulbul. Configurable for the same reason as the recogniser: vendor model names
#: change, and a hard-coded one is a bug waiting to happen.
SPEECH_TO_TEXT_URL = env("SPEECH_TO_TEXT_URL", default="https://api.sarvam.ai/speech-to-text")
# saaras:v2 was rejected by the API; v3 is current and accepts file uploads.
SPEECH_TO_TEXT_MODEL = env("SPEECH_TO_TEXT_MODEL", default="saaras:v3")
SPEECH_TO_TEXT_PROVIDER = env("SPEECH_TO_TEXT_PROVIDER", default="sarvam")
SPEECH_MAX_BYTES = env.int("SPEECH_MAX_BYTES", default=12 * 1024 * 1024)
SPEECH_TIMEOUT_SECONDS = env.int("SPEECH_TIMEOUT_SECONDS", default=60)
TEXT_TO_SPEECH_URL = env("TEXT_TO_SPEECH_URL", default="https://api.sarvam.ai/text-to-speech")
TEXT_TO_SPEECH_MODEL = env("TEXT_TO_SPEECH_MODEL", default="bulbul:v3")
# bulbul:v3 rejects the v2 speaker list. "priya" is a v3 voice; anushka is not.
TEXT_TO_SPEECH_SPEAKER = env("TEXT_TO_SPEECH_SPEAKER", default="priya")
#: TTS endpoints cap request length; a long answer is sent in sentence-sized pieces.
TEXT_TO_SPEECH_MAX_CHARS = env.int("TEXT_TO_SPEECH_MAX_CHARS", default=480)

AGENTS_WORKER_MAX_TOKENS = env.int("AGENTS_WORKER_MAX_TOKENS", default=2500)
AGENTS_TOKEN_BUDGET = env.int("AGENTS_TOKEN_BUDGET", default=40000)
#: A specialist returns structured evidence, so thinking there is pure cost — and on a
#: provider that thinks by default it is what eats the whole budget. "off" sends an
#: explicit null; "low"/"high"/"max" or "" (provider default) are also accepted.
AGENTS_WORKER_REASONING_EFFORT = env("AGENTS_WORKER_REASONING_EFFORT", default="off")
#: The main answer. "off" is the default because the pipeline already reasons
#: structurally — a planner, specialists and a critic — so paying a second time for the
#: model to think is waste, and on a tight token budget it produces an empty answer
#: rather than a better one. Set "low"/"high"/"max" to trade cost for depth, or leave
#: blank to accept whatever the provider does by default.
LLM_REASONING_EFFORT = env("LLM_REASONING_EFFORT", default="off")
# Where an alert goes. Slack, Discord, or any webhook that accepts a JSON POST.
# Empty is a legitimate state — alerts are still recorded and visible in /v1/ops/health.
# An alert nobody sees is not an alert, so set this before real users arrive.
ALERT_WEBHOOK_URL = env("ALERT_WEBHOOK_URL", default="")

AGENTS_MAX_REWORK = env.int("AGENTS_MAX_REWORK", default=2)
# How many rounds of model-requested tool calls a single worker may make before it must
# answer. Each round is another model call, so this bounds both latency and spend; the
# arithmetic itself stays in the deterministic tools, never in the model. 0 disables the
# loop (a worker then answers in one pass, as before).
AGENTS_MAX_TOOL_CALLS = env.int("AGENTS_MAX_TOOL_CALLS", default=3)
AGENTS_MAX_ITERATIONS = env.int("AGENTS_MAX_ITERATIONS", default=25)
# How many specialists may work at once.
#
# The ceiling was 1 for a real reason: the run recorder writes to one database connection,
# and SQLite refuses concurrent writers. But that made every answer serial — four
# specialists at ~2s each is eight seconds of pure waiting before the composer even starts,
# which is most of why an answer felt slow.
#
# PostgreSQL handles concurrent writers, so the safe default is "as many as the plan has,
# up to four" there, and 1 on SQLite. Auto-detected rather than left to whoever remembers
# to set an env var.
AGENTS_MAX_CONCURRENCY = env.int(
    "AGENTS_MAX_CONCURRENCY",
    default=4 if "postgresql" in DATABASES["default"]["ENGINE"] else 1,
)


# --- Phase 5: tokens, subscriptions and payments --------------------------
METERING_ENABLED = env.bool("METERING_ENABLED", default=True)
TOKENS_SIGNUP_GRANT = env.int("TOKENS_SIGNUP_GRANT", default=20000)
BILLING_PERIOD_DAYS = env.int("BILLING_PERIOD_DAYS", default=30)
# DEF-CC-018 v0.3 amendment 1 (SIGN-15): characters per token, by script, for the estimate used ONLY when a real
# provider reports no usage.
# MEASURED 2026-11-16 on sarvam-105b (spec §9): the same passage in four languages, tokens = prompt_tokens(passage
# twice) - prompt_tokens(passage once): latin 4.53 (English), devanagari 3.99 (Hindi), tamil 4.15, telugu 3.43.
# MEASURED 2026-11-16, DEF-CC-018b Part B (SIGN-16), same method and paragraph: bengali 4.15, gujarati 3.41,
# kannada 4.15, malayalam 3.54, odia 3.65, gurmukhi 3.30.
# One passage per language, translated by Claude (not native-reviewed).
# UNVERIFIED starting value, not measured: other (2.0), for scripts outside these ten.
USAGE_ESTIMATE_CHARS_PER_TOKEN = {
    "latin": 4.53,
    "devanagari": 3.99, "tamil": 4.15, "telugu": 3.43,
    "bengali": 4.15, "gujarati": 3.41, "kannada": 4.15, "malayalam": 3.54, "odia": 3.65, "gurmukhi": 3.30,
    "other": 2.0,
}

PAYMENT_GATEWAY = env("PAYMENT_GATEWAY", default="razorpay")
RAZORPAY_KEY_ID = env("RAZORPAY_KEY_ID", default="")
RAZORPAY_KEY_SECRET = env("RAZORPAY_KEY_SECRET", default="")
RAZORPAY_WEBHOOK_SECRET = env("RAZORPAY_WEBHOOK_SECRET", default="")

# --- Phase 6: conversation persistence ------------------------------------
PERSIST_CONVERSATIONS = env.bool("PERSIST_CONVERSATIONS", default=True)
# DEF-001 (SIGN-17): a read-only share link expires. The owner may choose 1 to SHARE_LINK_MAX_TTL_DAYS days; a request
# over the maximum is refused, never clipped.
SHARE_LINK_TTL_DAYS = 30
SHARE_LINK_MAX_TTL_DAYS = 90

# --- Phase 6: the frontend is a separate origin ---------------------------
CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS", default=["http://localhost:3000"])
CORS_ALLOW_CREDENTIALS = False  # we use bearer tokens, not cookies
CORS_ALLOW_HEADERS = [
    "accept", "authorization", "content-type", "x-request-id", "idempotency-key",
]

# --- Phase 7: verification, cost and service objectives --------------------
OUTPUT_VERIFICATION_ENABLED = env.bool("OUTPUT_VERIFICATION_ENABLED", default=True)
# Item 8 (SIGN-46): scanned PDFs are read with Sarvam Document AI "Parse" when the founder asks (SALAAR pays
# Rs 0.50 a page; at most this many pages per file). Needs the Sarvam key; off when the key is blank.
SARVAM_DOC_AI_ENABLED = env.bool("SARVAM_DOC_AI_ENABLED", default=True)
SARVAM_PARSE_MAX_PAGES = env.int("SARVAM_PARSE_MAX_PAGES", default=20)
OUTPUT_FAITHFULNESS_TARGET = env.float("OUTPUT_FAITHFULNESS_TARGET", default=0.6)

GLOBAL_DAILY_TOKEN_BUDGET = env.int("GLOBAL_DAILY_TOKEN_BUDGET", default=50_000_000)
USER_HOURLY_TOKEN_CAP = env.int("USER_HOURLY_TOKEN_CAP", default=2_000_000)
COST_ANOMALY_USER_SHARE = env.float("COST_ANOMALY_USER_SHARE", default=0.25)
# DEF-CC-066 (SIGN-49): the share alarm needs a real day of use - this many tokens, by this many people.
COST_ANOMALY_MIN_GLOBAL_TOKENS = env.int("COST_ANOMALY_MIN_GLOBAL_TOKENS", default=300_000)
COST_ANOMALY_MIN_USERS = env.int("COST_ANOMALY_MIN_USERS", default=3)

SLO_P95_LATENCY_MS = env.int("SLO_P95_LATENCY_MS", default=3000)
SLO_ERROR_RATE = env.float("SLO_ERROR_RATE", default=0.005)

# --- Phase 9: live sources (Decision D10) ----------------------------------
# Configuration is data. Each entry is a dict; see .env.example for the shape.
# Empty by default, because no source has been authorised yet.
KNOWLEDGE_SOURCES = env.json("KNOWLEDGE_SOURCES", default=[])
SOURCE_FETCH_TIMEOUT = env.float("SOURCE_FETCH_TIMEOUT", default=20.0)
SOURCE_FETCH_MAX_BYTES = env.int("SOURCE_FETCH_MAX_BYTES", default=5_000_000)
SOURCE_FETCH_MAX_RETRIES = env.int("SOURCE_FETCH_MAX_RETRIES", default=3)
SOURCE_FETCH_MIN_INTERVAL = env.float("SOURCE_FETCH_MIN_INTERVAL", default=1.0)
SOURCE_USER_AGENT = env("SOURCE_USER_AGENT", default="SALAAR/1.0 (+https://startoindia.com/bot)")

CELERY_TIMEZONE = env("CELERY_TIMEZONE", default="Asia/Kolkata")
CELERY_BEAT_SCHEDULE = {
    "refresh-knowledge-sources": {
        "task": "knowledge.refresh_sources",
        "schedule": crontab(hour=3, minute=15),
    },
    # Every minute. A five-minute outage is five minutes of a customer losing confidence;
    # the per-rule cooldown is what keeps this from becoming noise.
    "check-alerts": {
        "task": "ops.check_alerts",
        "schedule": crontab(minute="*"),
    },
    # Nightly usage rollup, so "how much have we actually run?" has an answer that
    # survives a deploy.
    "rollup-usage": {
        "task": "ops.rollup_usage",
        "schedule": crontab(hour=0, minute=20),
    },
}

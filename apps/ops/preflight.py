"""Pre-deployment checks.

Run before serving traffic, and in the container's start command. Every check is
something that has actually broken a deployment: a pending migration, a missing
extension, an unseeded catalogue, a provider that cannot answer.

It fails closed. A deployment that cannot answer is worse than one that does not
start, because the first one looks healthy from the outside.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""

    def as_dict(self) -> dict:
        return {"name": self.name, "ok": self.ok, "detail": self.detail}


def _check_system() -> Check:
    try:
        call_command("check", verbosity=0)
        return Check("django system check", True)
    except Exception as exc:  # noqa: BLE001 - the message is the point
        return Check("django system check", False, str(exc)[:200])


def _check_database() -> Check:
    try:
        connection.ensure_connection()
        return Check("database reachable", True, connection.vendor)
    except Exception as exc:  # noqa: BLE001
        return Check("database reachable", False, str(exc)[:200])


def _check_migrations() -> Check:
    try:
        executor = MigrationExecutor(connection)
        pending = executor.migration_plan(executor.loader.graph.leaf_nodes())
        if pending:
            names = ", ".join(f"{m.app_label}.{m.name}" for m, _ in pending[:4])
            return Check("migrations applied", False, f"{len(pending)} pending: {names}")
        return Check("migrations applied", True)
    except Exception as exc:  # noqa: BLE001
        return Check("migrations applied", False, str(exc)[:200])


def _check_vector_extension() -> Check:
    if connection.vendor != "postgresql":
        return Check("pgvector extension", True, f"skipped on {connection.vendor}")
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
            present = cursor.fetchone() is not None
        return Check("pgvector extension", present,
                     "" if present else "CREATE EXTENSION vector is missing")
    except Exception as exc:  # noqa: BLE001
        return Check("pgvector extension", False, str(exc)[:200])


def _check_llm_provider() -> Check:
    real = [
        name for name, cfg in settings.LLM_PROVIDERS.items()
        if cfg.get("kind") != "fake" and cfg.get("api_key")
    ]
    if real:
        return Check("llm provider configured", True, ", ".join(sorted(real)))
    if settings.LLM_ALLOW_FAKE_FALLBACK:
        return Check("llm provider configured", True, "fake provider (fallback allowed)")
    return Check("llm provider configured", False,
                 "no provider has an API key and fake fallback is disabled")


def _check_plans() -> Check:
    try:
        from apps.billing.models import Plan

        count = Plan.objects.filter(is_active=True).count()
        return Check("plan catalogue seeded", count > 0, f"{count} active plan(s)")
    except Exception as exc:  # noqa: BLE001
        return Check("plan catalogue seeded", False, str(exc)[:200])


def _check_frontend() -> Check:
    index = Path(settings.BASE_DIR) / "frontend" / "index.html"
    return Check("frontend present", index.exists(), str(index))


def _check_objectives() -> Check:
    problems = []
    if settings.SLO_P95_LATENCY_MS <= 0:
        problems.append("SLO_P95_LATENCY_MS")
    if settings.SLO_ERROR_RATE <= 0:
        problems.append("SLO_ERROR_RATE")
    if settings.GLOBAL_DAILY_TOKEN_BUDGET <= 0:
        problems.append("GLOBAL_DAILY_TOKEN_BUDGET")
    return Check("service objectives and budgets set", not problems,
                 f"unset: {', '.join(problems)}" if problems else "ok")


def _check_embedder() -> Check:
    """Retrieval and every upload depend on this. A chat-only provider here produces a
    404 on each request and takes four features down with it, so fail the gate."""
    from apps.knowledge.embeddings import NO_EMBEDDINGS_API, get_embedder

    provider = settings.EMBEDDING_PROVIDER
    real = "set EMBEDDING_PROVIDER=openai and an embeddings-only OPENAI_API_KEY"
    if provider in NO_EMBEDDINGS_API:
        return Check("embedding provider usable", False,
                     f"'{provider}' serves chat but has no embeddings endpoint — {real}")
    # PROD-EMBED-01: outside development, fake vectors are a silent outage of search, not a fallback.
    config = settings.LLM_PROVIDERS.get(provider) or {}
    uses_fake = provider == "fake" or not str(config.get("api_key") or "").strip()
    if uses_fake and not settings.DEBUG:
        return Check("embedding provider usable", False,
                     f"'{provider}' would run search on the fake embedder — {real}")
    try:
        get_embedder()
    except Exception as exc:  # noqa: BLE001 - any failure here breaks search and upload
        return Check("embedding provider usable", False, str(exc)[:120])
    return Check("embedding provider usable", True, provider)


def _check_default_provider() -> Check:
    """The provider the app will actually use — and whether it has a key.

    A build configured for `openai` with no OpenAI key looks completely healthy until the
    first question, then fails with "openai is unreachable". That is a configuration trap,
    not a bug, and it belongs in preflight rather than in a user's chat window.
    """
    from django.conf import settings as dj

    name = (getattr(dj, "LLM_FAST_PROVIDER", "")
            or getattr(dj, "LLM_DEFAULT_PROVIDER", "fake"))
    providers = getattr(dj, "LLM_PROVIDERS", None) or {}
    config = providers.get(name)
    if config is None:
        return Check("default provider", False, f"{name!r} is not a known provider")

    kind = config.get("kind", name)
    if kind == "fake":
        return Check("default provider", True,
                     "fake — no API calls, fine for development and tests")

    key = str(config.get("api_key") or "").strip()
    if not key:
        return Check("default provider", False,
                     f"{name} has no api_key — every question will fail. "
                     f"Set {kind.upper()}_API_KEY, or set LLM_DEFAULT_PROVIDER=fake.")
    return Check("default provider", True, f"{name} — key present")


CHECKS = (
    _check_system,
    _check_database,
    _check_migrations,
    _check_vector_extension,
    _check_llm_provider,
    _check_default_provider,
    _check_embedder,
    _check_plans,
    _check_objectives,
    _check_frontend,
)


def run_checks() -> list[Check]:
    return [check() for check in CHECKS]

"""The deployment gate."""
import pytest
from django.core.management import call_command

from apps.ops import preflight


@pytest.fixture(autouse=True)
def real_embedder(settings):
    """PROD-EMBED-01: a healthy deployment embeds with a real provider. A synthetic key; nothing calls out."""
    settings.EMBEDDING_PROVIDER = "openai"
    settings.LLM_PROVIDERS = {**settings.LLM_PROVIDERS,
                              "openai": {**settings.LLM_PROVIDERS.get("openai", {}),
                                         "api_key": "synthetic-embeddings-key"}}


def test_every_check_passes_in_a_healthy_environment(db):
    results = preflight.run_checks()
    failed = [r for r in results if not r.ok]
    assert not failed, [r.as_dict() for r in failed]


def test_the_checks_cover_the_things_that_break_deploys(db):
    names = {r.name for r in preflight.run_checks()}
    assert {
        "database reachable",
        "migrations applied",
        "pgvector extension",
        "llm provider configured",
        "plan catalogue seeded",
        "service objectives and budgets set",
        "frontend present",
    } <= names


def test_the_command_passes_and_reports(capsys, db):
    call_command("preflight")
    output = capsys.readouterr().out
    assert "all" in output and "checks passed" in output


def test_a_failing_check_stops_the_deploy(monkeypatch, db):
    monkeypatch.setattr(preflight, "CHECKS",
                        (lambda: preflight.Check("deliberate failure", False, "because"),))
    with pytest.raises(SystemExit) as excinfo:
        call_command("preflight")
    assert excinfo.value.code == 1


@pytest.mark.django_db
def test_an_unseeded_catalogue_is_a_failure():
    from apps.billing.models import Plan

    Plan.objects.update(is_active=False)
    check = preflight._check_plans()
    assert check.ok is False
    assert "0 active" in check.detail

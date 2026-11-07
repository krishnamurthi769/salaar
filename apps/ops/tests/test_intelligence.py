"""Tests for SALAAR Intelligence & Benchmark endpoints with data integrity checks."""
import pytest
from rest_framework.test import APIClient


@pytest.fixture
def client():
    return APIClient()


@pytest.mark.django_db
def test_intelligence_overview_endpoint(client):
    res = client.get("/v1/intelligence/overview")
    assert res.status_code == 200
    data = res.json()
    assert "version" in data
    assert "kpis" in data
    assert len(data["kpis"]) >= 10
    kpi_ids = [k["id"] for k in data["kpis"]]
    assert "financial_calc_accuracy" in kpi_ids
    assert "citation_accuracy" in kpi_ids
    assert "factual_grounding" in kpi_ids
    assert "cost_per_task_inr" in kpi_ids
    assert "concurrent_stress_load" in kpi_ids

    # Validate truthful data states: no ungrounded static claims marked as verified
    for kpi in data["kpis"]:
        assert kpi["status"] in ("verified", "preliminary", "not_measured", "illustrative", "stale")
        assert "definition" in kpi
        assert "formula" in kpi
        assert "source" in kpi
        if kpi["status"] == "not_measured":
            assert kpi["value"] == "Not yet measured"
            assert kpi["sample_size"] == 0


@pytest.mark.django_db
def test_intelligence_models_endpoint(client):
    res = client.get("/v1/intelligence/models")
    assert res.status_code == 200
    data = res.json()
    assert data["evaluation_type"] == "base_model_api"
    assert "categories" in data
    assert len(data["categories"]) == 22
    assert "models" in data
    assert len(data["models"]) >= 5
    model_ids = [m["id"] for m in data["models"]]
    assert "sarvam-105b" in model_ids
    assert "gpt-4o" in model_ids
    assert "claude-3-5-sonnet" in model_ids
    assert "gemini-1-5-pro" in model_ids
    assert "gemini-2-0-flash" in model_ids

    # Verify model metadata fields
    for m in data["models"]:
        assert "provider" in m
        assert "context_window" in m
        assert "pricing" in m
        assert "official_url" in m
        assert "verified_date" in m

    # Test filtering by category
    res_cat = client.get("/v1/intelligence/models?category=financial_reasoning")
    assert res_cat.status_code == 200
    cat_data = res_cat.json()
    assert len(cat_data["categories"]) == 1
    assert cat_data["categories"][0]["id"] == "financial_reasoning"

    # Test filtering by provider
    res_prov = client.get("/v1/intelligence/models?provider=OpenAI")
    assert res_prov.status_code == 200
    prov_data = res_prov.json()
    assert all(m["provider"] == "OpenAI" for m in prov_data["models"])


@pytest.mark.django_db
def test_intelligence_systems_endpoint(client):
    res = client.get("/v1/intelligence/systems")
    assert res.status_code == 200
    data = res.json()
    assert data["evaluation_type"] == "agent_system_architecture"
    assert "systems" in data
    system_ids = [s["id"] for s in data["systems"]]
    assert "salaar_full_system" in system_ids
    assert "two_stage_baseline" in system_ids
    assert "single_agent_baseline" in system_ids
    for s in data["systems"]:
        assert "components" in s
        assert "metrics" in s
        assert "task_completion" in s["metrics"]


@pytest.mark.django_db
def test_intelligence_platforms_endpoint(client):
    res = client.get("/v1/intelligence/platforms")
    assert res.status_code == 200
    data = res.json()
    assert "sections" in data
    assert len(data["sections"]) == 4
    assert "products" in data
    assert "disclaimer" in data
    for sec in data["sections"]:
        assert "title" in sec
        assert "dimensions" in sec
        for dim in sec["dimensions"]:
            assert "name" in dim
            assert "status" in dim
            for platform_key in ("salaar", "chatgpt", "claude", "gemini"):
                assert dim["status"][platform_key] in (
                    "Available",
                    "Partially available",
                    "Requires integration",
                    "Not verified",
                    "Not applicable",
                )


@pytest.mark.django_db
def test_intelligence_indic_endpoint(client):
    res = client.get("/v1/intelligence/indic")
    assert res.status_code == 200
    data = res.json()
    assert "languages" in data
    assert len(data["languages"]) == 6
    assert "scenarios" in data
    assert len(data["scenarios"]) >= 3
    assert "indic_advantages" in data
    lang_codes = [l["code"] for l in data["languages"]]
    assert "hi-Latn" in lang_codes
    assert "te-IN" in lang_codes
    assert "ta-IN" in lang_codes

    # Verify no undefined / missing content in scenarios
    for sc in data["scenarios"]:
        assert "id" in sc
        assert "title" in sc
        assert "domain" in sc
        assert "prompts" in sc
        assert "responses" in sc
        assert "key_figures" in sc
        assert "financial_verified" in sc
        assert sc["financial_verified"] is True
        for lc in ("hi-Latn", "en-IN", "hi-IN", "te-IN"):
            assert lc in sc["prompts"]
            assert len(sc["prompts"][lc]) > 10
            assert lc in sc["responses"]
            assert len(sc["responses"][lc]) > 20


@pytest.mark.django_db
def test_intelligence_positioning_endpoint(client):
    res = client.get("/v1/intelligence/positioning")
    assert res.status_code == 200
    data = res.json()
    assert "personas" in data
    assert len(data["personas"]) == 5
    assert "workflow" in data
    assert len(data["workflow"]) == 5
    assert "advantages" in data
    assert len(data["advantages"]) == 8
    assert "limitations" in data
    assert len(data["limitations"]) == 3
    for adv in data["advantages"]:
        assert "feature_ref" in adv
        assert "evidence_badge" in adv

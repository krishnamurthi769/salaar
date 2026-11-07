"""
Comprehensive End-to-End Test Suite for SALAAR Phase 06:
Founder Workspace, Cost-Aware Model Routing, Document Collections RAG, and Runway Analytics.
"""

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.agents.tools import execute_tool
from apps.guardrails.service import GuardService
from apps.knowledge.ingestion import create_document, process_document
from apps.knowledge.models import Document
from apps.knowledge.retrieval import retrieve
from apps.knowledge.statutory import STATUTORY_REGISTRY
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.llm.task_router import TaskCategory, calculate_cost_inr, classify_task, route_founder_task
from apps.pipeline.intent import analyze
from apps.pipeline.pipeline import ChatPipeline

PASSWORD = "test-password-founder-workspace-42"


@pytest.fixture
def founder(db):
    user = get_user_model().objects.create_user(email="founder_workspace@example.com", password=PASSWORD)
    from apps.billing.services import TokenService
    TokenService.ensure_signup_grant(user)
    return user


@pytest.fixture
def stranger(db):
    return get_user_model().objects.create_user(email="stranger_workspace@example.com", password=PASSWORD)


def test_classify_and_route_simple_query():
    """Simple greetings should route to SIMPLE_QUERY and avoid multi-agent overhead."""
    cat = classify_task("Hello! Who are you?")
    assert cat == TaskCategory.SIMPLE_QUERY

    decision = route_founder_task("Hi there")
    assert decision.category == TaskCategory.SIMPLE_QUERY
    assert decision.tier == "fast"
    assert decision.requires_agents is False
    assert decision.estimated_cost_inr > 0.0


def test_classify_and_route_financial_and_runway():
    """Runway and budget queries should route to FINANCIAL_ANALYSIS."""
    cat = classify_task("What is my monthly burn rate and runway with ₹15 lakh cash?")
    assert cat == TaskCategory.FINANCIAL_ANALYSIS

    decision = route_founder_task("What is my monthly burn rate and runway with ₹15 lakh cash?")
    assert decision.category == TaskCategory.FINANCIAL_ANALYSIS
    assert decision.tier == "strong"
    assert decision.requires_agents is True
    assert "calculator" in decision.requires_tools


def test_deterministic_runway_calculator_tool():
    """Verify exact runway calculation logic via agent tools."""
    # Scenario A: Cash 12 lakh, burn 2 lakh/month -> 6.0 months runway (healthy / at gate)
    res = execute_tool("runway_calculator", {"cash_balance": 1200000, "monthly_burn": 200000, "monthly_revenue": 0})
    assert res["runway_months"] == 6.0
    assert res["has_six_months_runway"] is True
    assert res["status"] in ("healthy", "warning")

    # Scenario B: Cash 5 lakh, burn 1.5 lakh/month -> 3.3 months runway (critical / insufficient)
    res_short = execute_tool("runway_calculator", {"cash_balance": 500000, "monthly_burn": 150000})
    assert res_short["runway_months"] == 3.3
    assert res_short["has_six_months_runway"] is False
    assert res_short["status"] == "critical"

    # Scenario C: Profitable / Breakeven
    res_profit = execute_tool("runway_calculator", {"cash_balance": 1000000, "monthly_burn": 100000, "monthly_revenue": 150000})
    assert res_profit["status"] == "profitable_or_breakeven"
    assert res_profit["runway_months"] == 999.0


def test_cloud_kitchen_intelligent_clarification():
    """Ambiguous cloud kitchen query triggers structured clarification with operating model options."""
    intent = analyze("Help me launch a cloud kitchen with ₹5 lakh")
    assert intent.needs_clarification is True
    q_ids = [q.id for q in intent.questions]
    assert "operating_model" in q_ids or "location" in q_ids

    # Answering the clarification proceeds without looping
    intent_reply = analyze("In Hyderabad, focusing on Biryani / Indian bowls", answered_clarification=True)
    assert intent_reply.needs_clarification is False


@pytest.mark.django_db
def test_document_collection_ingest_and_filter(api_client, founder):
    """Verify document upload with collection assignment, chunking, and API filtering."""
    token = api_client.post("/v1/auth/login", {"email": founder.email, "password": PASSWORD}, format="json").json()["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    # Upload document into 'finance' collection
    doc_payload = {
        "title": "Q3 Financial Projections & Cash Flow",
        "collection": "finance",
        "text": "Current cash balance is ₹24,00,000. Monthly fixed burn is ₹3,00,000. Expected monthly revenue is ₹50,000.",
    }
    resp = api_client.post("/v1/documents", doc_payload, format="json")
    assert resp.status_code == 202
    doc_id = resp.json()["id"]

    # Filter by collection
    list_finance = api_client.get("/v1/documents?collection=finance").json()
    items = list_finance.get("results", list_finance)
    assert any(d["id"] == doc_id for d in items)

    # Filter by non-matching collection
    list_legal = api_client.get("/v1/documents?collection=legal").json()
    items_legal = list_legal.get("results", list_legal)
    assert not any(d["id"] == doc_id for d in items_legal)

    # Inspect chunks endpoint
    chunks_resp = api_client.get(f"/v1/documents/{doc_id}/chunks")
    assert chunks_resp.status_code == 200
    chunks = chunks_resp.json().get("results", chunks_resp.json())
    assert len(chunks) >= 1
    assert "₹24,00,000" in chunks[0]["text"]


@pytest.mark.django_db
def test_cross_tenant_document_rag_isolation(founder, stranger):
    """Ensure Stranger cannot retrieve Founder's confidential business document."""
    doc = create_document(
        owner=founder,
        title="Founder Confidential Cap Table",
        text="Founder owns 85% equity, angel investor holds 15% preferred shares.",
        collection="finance",
    )
    process_document(doc.id)

    # Retrieval executed as founder matches
    found = retrieve(query="Who owns the equity and shares?", owner=founder)
    assert len(found.evidence) >= 1
    assert doc.title in found.evidence[0].title

    # Retrieval executed as stranger must return ZERO evidence
    stranger_res = retrieve(query="Who owns the equity and shares?", owner=stranger)
    assert len(stranger_res.evidence) == 0


def test_statutory_fssai_threshold_2026():
    """Verify statutory legal grounding incorporates revised official FSSAI 2026 threshold."""
    rule = STATUTORY_REGISTRY.get("FSSAI_REGISTRATION")
    assert rule is not None
    assert "₹1.5 Crore" in rule.applicable_conditions
    assert "69c6a23234827order_27032026.pdf" in rule.official_source_url
    assert rule.human_verification_status == "VERIFIED_STATUTE"


def test_cost_calculation_accounting():
    """Audit token calculation at verified Sarvam rates."""
    # Sarvam published rates: Input ₹15/1M, Cached ₹5/1M, Output ₹60/1M
    cost = calculate_cost_inr("sarvam", "sarvam-105b", input_tokens=1000, output_tokens=1000, cached_input_tokens=0)
    # 1k * 0.015/1k + 1k * 0.060/1k = 0.075 INR
    assert cost == 0.075


@pytest.mark.parametrize("query,expected_lang", [
    ("ನನ್ನ ಕ್ಲೌಡ್ ಕಿಚನ್ ಪ್ರಾರಂಭಿಸಲು ಎಷ್ಟು ಬಂಡವಾಳ ಬೇಕು?", "kn-IN"),
    ("హైదరాబాద్‌లో క్లೌడ్ కిచెన్ ప్రారంభించడానికి లైసెన్స్‌లు ఏమిటి?", "te-IN"),
    ("சென்னை கிளவுட் கிச்சன் தொடங்க எவ்வளவு செலவாகும்?", "ta-IN"),
    ("क्लाउड किचन शुरू करने के लिए FSSAI रजिस्ट्रेशन कैसे करें?", "hi-IN"),
    ("Hyderabad me 5 lakh budget me cloud kitchen start karne ka plan batao", "hi-Latn"),
    ("What are the break-even unit economics for a food startup in Bengaluru?", "en-IN"),
])
def test_indic_multilingual_intent_parsing(query, expected_lang):
    """Verify intent resolution across all 6 targeted Indian languages."""
    intent = analyze(query)
    assert intent.language == expected_lang

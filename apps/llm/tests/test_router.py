import pytest
from django.test import override_settings

from apps.llm.budget import Budget
from apps.llm.registry import clear_cache
from apps.llm.router import ModelRouter
from apps.llm.types import ChatMessage

MESSAGES = [ChatMessage(role="user", content="hello")]


@pytest.fixture(autouse=True)
def _clear():
    clear_cache()
    yield
    clear_cache()


def test_router_prefers_the_configured_provider():
    router = ModelRouter()
    choice = router.choose("fast")
    assert choice.provider == "fake"
    assert choice.tier == "fast"


@override_settings(
    LLM_TIERS={"fast": {"provider": "openai", "model": "gpt-4o-mini"}},
    LLM_PROVIDERS={
        "fake": {"kind": "fake"},
        "openai": {"kind": "openai", "api_key": "", "base_url": "https://x", "models": {}},
    },
    LLM_PROVIDER_PREFERENCE=["fake"],
)
def test_router_falls_through_when_a_provider_has_no_credentials():
    choice = ModelRouter().choose("fast")
    assert choice.provider == "fake"


def test_router_charges_the_budget():
    budget = Budget(max_tokens=10_000)
    router = ModelRouter(budget=budget)
    router.complete(MESSAGES, tier="fast")
    assert budget.used_tokens > 0

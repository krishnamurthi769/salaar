"""The provider contract.

No API key is needed: a mock transport stands in for the provider, so these tests
assert the *shape of what we send* and how we parse what comes back. That is the part
that breaks when a provider changes, and the part a key would otherwise be needed to
discover.
"""
import json

import httpx
import pytest

from apps.llm.errors import ProviderAuthError, ProviderBadRequest
from apps.llm.providers.openai import OpenAICompatibleProvider
from apps.llm.providers.sarvam import SarvamProvider
from apps.llm.types import ChatMessage

MESSAGES = [ChatMessage(role="system", content="You are SALAAR."),
            ChatMessage(role="user", content="Analyse the market.")]


def provider_for(handler, cls=SarvamProvider):
    return cls(api_key="test-key", base_url="https://api.example.com/v1",
               transport=httpx.MockTransport(handler), max_retries=1)


def test_the_request_is_openai_compatible():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["method"] = request.method
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={
            "model": "sarvam-m",
            "choices": [{"message": {"content": "Demand is rising."},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 4},
        })

    completion = provider_for(handler).complete(MESSAGES, model="sarvam-m", max_tokens=64)

    assert seen["method"] == "POST"
    assert seen["url"] == "https://api.example.com/v1/chat/completions"
    assert seen["auth"] == "Bearer test-key"
    body = seen["body"]
    assert body["model"] == "sarvam-m"
    assert body["stream"] is False
    assert body["max_tokens"] == 64
    assert body["messages"][0] == {"role": "system", "content": "You are SALAAR."}
    assert body["messages"][1]["role"] == "user"

    assert completion.text == "Demand is rising."
    assert completion.usage.input_tokens == 12
    assert completion.usage.output_tokens == 4
    assert completion.usage.total == 16


def test_a_json_schema_is_sent_as_response_format():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}}
    provider_for(handler).complete(MESSAGES, model="m", json_schema=schema)
    assert seen["response_format"]["type"] == "json_schema"
    assert seen["response_format"]["json_schema"]["schema"] == schema


def test_streaming_sends_stream_true_and_parses_sse():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        events = [
            {"choices": [{"delta": {"content": "Demand "}}]},
            {"choices": [{"delta": {"content": "is rising."}}]},
            {"choices": [], "usage": {"prompt_tokens": 9, "completion_tokens": 3}},
        ]
        body = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
        return httpx.Response(200, content=body.encode(),
                              headers={"content-type": "text/event-stream"})

    text = "".join(provider_for(handler).stream(MESSAGES, model="m"))
    assert seen["stream"] is True
    assert seen["stream_options"] == {"include_usage": True}
    assert text == "Demand is rising."


def test_a_rejected_key_is_an_auth_error():
    provider = provider_for(lambda request: httpx.Response(401, json={"error": "bad key"}))
    with pytest.raises(ProviderAuthError):
        provider.complete(MESSAGES, model="m")


def test_a_bad_model_name_is_a_bad_request():
    provider = provider_for(lambda request: httpx.Response(404, json={"error": "no model"}))
    with pytest.raises(ProviderBadRequest):
        provider.complete(MESSAGES, model="does-not-exist")


def test_the_sarvam_and_openai_providers_share_one_implementation():
    assert issubclass(SarvamProvider, OpenAICompatibleProvider)
    assert SarvamProvider.name == "sarvam"
    assert OpenAICompatibleProvider.name == "openai"


def test_sarvam_sends_both_of_its_accepted_auth_headers():
    """Sarvam's own header is api-subscription-key; Bearer is the compatibility one.
    Sending both means either works, and they carry the same key."""
    seen = {}

    def handler(request):
        seen["subscription"] = request.headers.get("api-subscription-key")
        seen["bearer"] = request.headers.get("authorization")
        return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    provider_for(handler).complete(MESSAGES, model="sarvam-105b")
    assert seen["subscription"] == "test-key"
    assert seen["bearer"] == "Bearer test-key"


def test_the_base_url_is_normalised():
    provider = provider_for(lambda request: httpx.Response(200, json={}),
                            cls=OpenAICompatibleProvider)
    assert provider.base_url == "https://api.example.com/v1"


def test_thinking_can_be_turned_off_explicitly():
    """Sarvam's V1 endpoint thinks by default, so "off" has to be an explicit null.
    Without it, a specialist asking for JSON spends its whole budget thinking."""
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    provider_for(handler).complete(MESSAGES, model="m", reasoning_effort="off")
    assert "reasoning_effort" in seen
    assert seen["reasoning_effort"] is None


def test_a_reasoning_level_is_passed_through():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    provider_for(handler).complete(MESSAGES, model="m", reasoning_effort="high")
    assert seen["reasoning_effort"] == "high"


def test_the_key_is_omitted_when_effort_is_not_set():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    provider_for(handler).complete(MESSAGES, model="m")
    assert "reasoning_effort" not in seen, "the provider's own default should apply"


def test_the_router_forwards_reasoning_effort_when_streaming(settings):
    """The pipeline sets this on the main answer. A router that silently drops it would
    look like the setting did nothing at all."""
    from apps.llm.router import ModelRouter

    # point the tier at sarvam, or the router would pick the fake provider
    settings.LLM_TIERS = {**settings.LLM_TIERS,
                          "fast": {"provider": "sarvam", "model": "sarvam-105b"}}
    settings.LLM_PROVIDERS = {**settings.LLM_PROVIDERS,
                              "sarvam": {**settings.LLM_PROVIDERS["sarvam"], "api_key": "k"}}
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, content=b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\ndata: [DONE]\n\n',
                              headers={"content-type": "text/event-stream"})

    provider = provider_for(handler)
    router = ModelRouter(providers={"sarvam": provider})
    text = "".join(router.stream(MESSAGES, tier="fast", reasoning_effort="off"))
    assert text == "ok"
    assert seen["reasoning_effort"] is None, "off must reach the provider as a null"

"""Provider behaviour: the fake provider's contract and the real providers' parsing,
exercised through httpx's MockTransport so no network is touched."""
import json

import httpx
import pytest

from apps.llm.errors import ProviderAuthError, ProviderTimeout
from apps.llm.providers.anthropic import AnthropicProvider
from apps.llm.providers.fake import FakeProvider, canned_for_schema
from apps.llm.providers.openai import OpenAICompatibleProvider
from apps.llm.types import ChatMessage

MESSAGES = [ChatMessage(role="user", content="analyse the market")]


def test_fake_provider_counts_calls_and_streams_in_order():
    provider = FakeProvider(reply="one two three")
    assert provider.calls == 0
    chunks = list(provider.stream(MESSAGES, model="m"))
    assert provider.calls == 1
    assert "".join(chunks) == "one two three"


def test_fake_provider_satisfies_a_json_schema():
    schema = {
        "type": "object",
        "required": ["goal", "confidence"],
        "properties": {"goal": {"type": "string"}, "confidence": {"type": "number"}},
    }
    provider = FakeProvider()
    result = provider.complete_json(MESSAGES, model="m", schema=schema)
    assert set(result) == {"goal", "confidence"}


def test_fake_provider_raises_until_failures_are_exhausted():
    provider = FakeProvider(fail_times=2)
    with pytest.raises(ProviderTimeout):
        provider.complete(MESSAGES, model="m")
    with pytest.raises(ProviderTimeout):
        provider.complete(MESSAGES, model="m")
    assert provider.complete(MESSAGES, model="m").text


def test_openai_provider_parses_a_completion():
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["model"] == "gpt-x"
        return httpx.Response(
            200,
            json={
                "model": "gpt-x",
                "choices": [{"message": {"content": "hello"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 4},
            },
        )

    provider = OpenAICompatibleProvider(
        api_key="k", base_url="https://api.example/v1", transport=httpx.MockTransport(handler)
    )
    completion = provider.complete(MESSAGES, model="gpt-x")
    assert completion.text == "hello"
    assert completion.usage.input_tokens == 11
    assert completion.usage.output_tokens == 4


def test_openai_provider_parses_an_sse_stream():
    def handler(request: httpx.Request) -> httpx.Response:
        lines = [
            'data: {"choices":[{"delta":{"content":"Hel"}}]}',
            'data: {"choices":[{"delta":{"content":"lo"}}]}',
            "data: [DONE]",
            "",
        ]
        return httpx.Response(200, text="\n".join(lines))

    provider = OpenAICompatibleProvider(
        api_key="k", base_url="https://api.example/v1", transport=httpx.MockTransport(handler)
    )
    assert "".join(provider.stream(MESSAGES, model="gpt-x")) == "Hello"


def test_anthropic_provider_parses_a_completion_and_lifts_the_system_prompt():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "claude-x",
                "content": [{"type": "text", "text": "hi"}],
                "usage": {"input_tokens": 3, "output_tokens": 1},
                "stop_reason": "end_turn",
            },
        )

    provider = AnthropicProvider(
        api_key="k", base_url="https://api.anthropic.com", transport=httpx.MockTransport(handler)
    )
    completion = provider.complete(
        [ChatMessage(role="system", content="be terse"), *MESSAGES], model="claude-x"
    )
    assert completion.text == "hi"
    assert captured["system"] == "be terse"
    assert all(turn["role"] != "system" for turn in captured["messages"])


def test_auth_errors_are_translated():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "bad key"})

    provider = OpenAICompatibleProvider(
        api_key="k", base_url="https://api.example/v1", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ProviderAuthError):
        provider.complete(MESSAGES, model="gpt-x")


def test_canned_for_schema_handles_nesting_and_enums():
    schema = {
        "type": "object",
        "properties": {
            "mode": {"type": "string", "enum": ["answer", "refuse"]},
            "items": {"type": "array", "items": {"type": "string"}},
        },
    }
    assert canned_for_schema(schema) == {"mode": "answer", "items": []}

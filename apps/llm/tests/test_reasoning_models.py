"""Hybrid-reasoning models.

`reply ''` with a 200 and 32 completion tokens is what a reasoning model looks like
when the client only reads `message.content`. These pin the fix, because the failure
is indistinguishable from a broken key or endpoint unless you handle it.
"""
import json

import httpx

from apps.llm.providers.openai import OpenAICompatibleProvider
from apps.llm.types import ChatMessage

MESSAGES = [ChatMessage(role="user", content="Say OK")]


def provider_for(handler):
    return OpenAICompatibleProvider(api_key="k", base_url="https://api.example.com/v1",
                                    transport=httpx.MockTransport(handler), max_retries=1)


def test_content_is_used_when_present():
    provider = provider_for(lambda r: httpx.Response(200, json={
        "choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 1}}))
    completion = provider.complete(MESSAGES, model="m")
    assert completion.text == "OK"
    assert completion.reasoning == ""


def test_reasoning_only_does_not_come_back_empty():
    """The exact failure: a 200, real tokens, and nothing in `content`."""
    provider = provider_for(lambda r: httpx.Response(200, json={
        "choices": [{"message": {"content": "", "reasoning_content": "Let me think..."},
                     "finish_reason": "length"}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 32}}))
    completion = provider.complete(MESSAGES, model="m")
    assert completion.text == "Let me think...", "the answer must not be empty"
    assert completion.reasoning == "Let me think...", "reasoning is recorded separately"
    assert completion.finish_reason == "length", "length tells us it was cut off"


def test_reasoning_alongside_content_is_not_folded_into_the_answer():
    provider = provider_for(lambda r: httpx.Response(200, json={
        "choices": [{"message": {"content": "OK", "reasoning_content": "thinking"},
                     "finish_reason": "stop"}]}))
    completion = provider.complete(MESSAGES, model="m")
    assert completion.text == "OK"
    assert completion.reasoning == "thinking"


def test_a_stream_of_reasoning_then_content_yields_only_the_answer():
    def handler(request):
        events = [
            {"choices": [{"delta": {"reasoning_content": "hmm"}}]},
            {"choices": [{"delta": {"reasoning_content": " still hmm"}}]},
            {"choices": [{"delta": {"content": "OK"}}]},
        ]
        body = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
        return httpx.Response(200, content=body.encode(),
                              headers={"content-type": "text/event-stream"})

    provider = provider_for(handler)
    text = "".join(provider.stream(MESSAGES, model="m"))
    assert text == "OK", "reasoning must not leak into the answer"
    assert provider.last_stream_had_reasoning is True


def test_a_stream_with_no_content_at_all_is_explainable():
    """Better to know it reasoned and stopped than to blame the endpoint."""
    def handler(request):
        events = [{"choices": [{"delta": {"reasoning_content": "thinking..."}}]}]
        body = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
        return httpx.Response(200, content=body.encode(),
                              headers={"content-type": "text/event-stream"})

    provider = provider_for(handler)
    assert "".join(provider.stream(MESSAGES, model="m")) == ""
    assert provider.last_stream_had_reasoning is True

"""DEF-CC-018b Part A (SIGN-16): the token counts a provider sends at the end of a stream are read and charged.

Sarvam sends a final `usage` event on a stream (measured in the DEF-CC-018 calibration); the stream code used to drop
it, so every real answer's composer call was charged on the estimate. The count is kept PER THREAD: providers are
cached once per process and production runs gunicorn with several threads, so a plain field on the shared provider
could hand one request's count to another.
"""
import json
import threading

import httpx

from apps.llm.providers.sarvam import SarvamProvider
from apps.llm.router import ModelRouter
from apps.llm.types import ChatMessage, Usage

MESSAGES = [ChatMessage(role="user", content="What is the rent?")]


def _sse(events):
    body = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
    return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})


def _stream_events(text, usage=None):
    events = [{"choices": [{"delta": {"content": word}}]} for word in text.split(" ")]
    if usage:
        events.append({"choices": [], "usage": {"prompt_tokens": usage[0], "completion_tokens": usage[1]}})
    return events


def _provider(handler):
    return SarvamProvider(api_key="test-key", base_url="https://api.example.com/v1",
                          transport=httpx.MockTransport(handler), max_retries=1)


def test_a_stream_that_reports_usage_is_read_and_recorded_as_measured():
    provider = _provider(lambda request: _sse(_stream_events("The rent is 18000.", usage=(166, 16))))
    router = ModelRouter(providers={"sarvam": provider})
    "".join(router.stream(MESSAGES, provider="sarvam", model="sarvam-105b"))
    assert provider.last_stream_usage == Usage(input_tokens=166, output_tokens=16)
    [call] = router.usage.calls
    assert (call.input_tokens, call.output_tokens, call.basis) == (166, 16, "measured")


def test_a_stream_without_usage_stays_estimated():
    provider = _provider(lambda request: _sse(_stream_events("The rent is 18000.")))
    router = ModelRouter(providers={"sarvam": provider})
    "".join(router.stream(MESSAGES, provider="sarvam", model="sarvam-105b"))
    assert provider.last_stream_usage is None
    [call] = router.usage.calls
    assert call.basis == "estimated"


def test_a_second_stream_does_not_inherit_the_first_streams_count():
    replies = iter([_stream_events("first", usage=(10, 2)), _stream_events("second")])
    provider = _provider(lambda request: _sse(next(replies)))
    "".join(provider.stream(MESSAGES, model="sarvam-105b"))
    assert provider.last_stream_usage == Usage(10, 2)
    "".join(provider.stream(MESSAGES, model="sarvam-105b"))          # the provider itself resets, not only the router
    assert provider.last_stream_usage is None


def test_two_threads_on_one_shared_provider_each_keep_their_own_count():
    """Both threads finish their streams before either reads: a plain field would show both the same value."""
    def handler(request):
        asked = json.loads(request.content)["messages"][-1]["content"]
        tokens = (100, 1) if asked == "A" else (200, 2)
        return _sse(_stream_events("reply", usage=tokens))

    provider = _provider(handler)
    both_streamed = threading.Barrier(2)
    seen = {}

    def worker(label):
        "".join(provider.stream([ChatMessage(role="user", content=label)], model="sarvam-105b"))
        both_streamed.wait(timeout=10)
        seen[label] = provider.last_stream_usage

    threads = [threading.Thread(target=worker, args=(label,)) for label in ("A", "B")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    assert seen == {"A": Usage(100, 1), "B": Usage(200, 2)}


def test_two_routers_sharing_one_provider_in_two_threads_charge_their_own_counts():
    """End to end through the router. The interleaving here is not forced past the chunk, so the deterministic
    proof of thread isolation is the provider-level test above; this one checks the router path end to end."""
    def handler(request):
        asked = json.loads(request.content)["messages"][-1]["content"]
        return _sse(_stream_events("reply", usage=(300, 3) if asked == "A" else (400, 4)))

    provider = _provider(handler)
    gate = threading.Barrier(2)
    recorded = {}

    def worker(label):
        router = ModelRouter(providers={"sarvam": provider})
        chunks = router.stream([ChatMessage(role="user", content=label)], provider="sarvam", model="sarvam-105b")
        for chunk in chunks:
            if chunk == "reply":
                gate.wait(timeout=10)                      # both threads mid-stream before either finishes
        [call] = router.usage.calls
        recorded[label] = (call.input_tokens, call.output_tokens, call.basis)

    threads = [threading.Thread(target=worker, args=(label,)) for label in ("A", "B")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
    assert recorded == {"A": (300, 3, "measured"), "B": (400, 4, "measured")}


def test_a_non_streamed_call_collected_from_a_stream_is_measured():
    """An endpoint that refuses stream:false: the completion is collected from the stream, with its counts."""
    def handler(request):
        if not json.loads(request.content)["stream"]:
            return httpx.Response(400, json={"error": "stream only"})
        return _sse(_stream_events("collected reply", usage=(50, 7)))

    provider = _provider(handler)
    router = ModelRouter(providers={"sarvam": provider})
    completion = router.complete(MESSAGES, provider="sarvam", model="sarvam-105b")
    assert completion.text == "collectedreply"
    assert completion.usage == Usage(50, 7)
    [call] = router.usage.calls
    assert (call.input_tokens, call.output_tokens, call.basis) == (50, 7, "measured")

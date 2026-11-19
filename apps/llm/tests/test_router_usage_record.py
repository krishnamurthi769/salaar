"""DEF-CC-018 v0.3 decision 3 (SIGN-15): the router records what SERVED each call, and its usage.

The record is per router (the pipeline makes a fresh one per request). Each call notes the provider object that
actually served it, not the provider the request was routed to, its model, its input and output tokens, and whether
those were measured (reported by the provider) or estimated (script-aware, amendment 1). Only real providers
(Sarvam, OpenAI, Anthropic) are billable; the fake model never is.
"""
import math

import pytest

from apps.llm.errors import ProviderTimeout
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.llm.types import ChatMessage, Completion, Usage
from apps.llm.usage import UsageRecord

MESSAGES = [ChatMessage(role="user", content="What is the rent?")]


@pytest.fixture(autouse=True)
def _ratios(settings):
    settings.USAGE_ESTIMATE_CHARS_PER_TOKEN = {"latin": 4.0, "devanagari": 1.5, "tamil": 1.5, "telugu": 1.5,
                                               "other": 2.0}


class StubSarvam(FakeProvider):
    """A stand-in for a real provider: billable by name, with usage it reports (or not)."""
    name = "sarvam"

    def __init__(self, *, reply="The rent is 18000 rupees.", reported=(120, 30), stream_reported=None):
        super().__init__(reply=reply)
        self.reported = reported
        self.stream_reported = stream_reported
        self.last_stream_usage = None

    def complete(self, messages, *, model, **kwargs):
        self.calls += 1
        usage = Usage(*self.reported) if self.reported else Usage(0, 0)
        return Completion(text=self.reply, provider=self.name, model=model, usage=usage)

    def stream(self, messages, *, model, **kwargs):
        self.calls += 1
        for word in self.reply.split(" "):
            yield word + " "
        if self.stream_reported:
            self.last_stream_usage = Usage(*self.stream_reported)


def _router(**providers):
    return ModelRouter(providers=providers)


def test_a_measured_completion_is_recorded_as_billable_and_measured():
    router = _router(sarvam=StubSarvam(reported=(120, 30)))
    router.complete(MESSAGES, provider="sarvam", model="sarvam-105b")
    [call] = router.usage.calls
    assert (call.provider, call.model, call.input_tokens, call.output_tokens) == ("sarvam", "sarvam-105b", 120, 30)
    assert call.basis == "measured" and call.billable
    assert router.usage.billable_tokens == 150
    assert router.usage.basis == "measured"


def test_a_fake_served_call_is_recorded_but_never_billable():
    router = _router(fake=FakeProvider())
    router.complete(MESSAGES, provider="fake", model="fake")
    [call] = router.usage.calls
    assert call.provider == "fake" and not call.billable
    assert router.usage.billable_tokens == 0
    assert router.usage.basis is None
    assert router.usage.served_providers == ["fake"]


def test_the_served_provider_counts_not_the_routed_name():
    """Routed as "sarvam", served by the fake model: not billable."""
    router = _router(sarvam=FakeProvider())
    router.complete(MESSAGES, provider="sarvam", model="sarvam-105b")
    [call] = router.usage.calls
    assert call.provider == "fake" and not call.billable
    assert router.usage.billable_tokens == 0


def test_a_real_completion_that_reports_no_usage_is_estimated_from_the_text():
    reply = "The rent is 18000 rupees."
    router = _router(sarvam=StubSarvam(reply=reply, reported=None))
    router.complete(MESSAGES, provider="sarvam", model="sarvam-105b")
    [call] = router.usage.calls
    assert call.basis == "estimated" and call.billable
    assert call.input_tokens == math.ceil(len("What is the rent?") / 4.0)
    assert call.output_tokens == math.ceil(len(reply) / 4.0)


def test_a_stream_without_reported_usage_is_estimated_and_recorded_when_it_finishes():
    router = _router(sarvam=StubSarvam(reply="किराया 18000 रुपये है।"))
    chunks = router.stream(MESSAGES, provider="sarvam", model="sarvam-105b")
    next(chunks)
    assert router.usage.calls == []                        # nothing recorded until the stream completes
    text = "".join(["x"] + list(chunks))
    assert text
    [call] = router.usage.calls
    assert call.basis == "estimated" and call.billable
    assert call.output_tokens == math.ceil(len("किराया 18000 रुपये है। ") / 1.5)


def test_a_stream_whose_provider_reports_usage_is_measured():
    router = _router(sarvam=StubSarvam(stream_reported=(200, 40)))
    "".join(router.stream(MESSAGES, provider="sarvam", model="sarvam-105b"))
    [call] = router.usage.calls
    assert (call.input_tokens, call.output_tokens, call.basis) == (200, 40, "measured")


def test_a_stream_that_fails_records_nothing():
    router = _router(fake=FakeProvider(fail_times=1))
    with pytest.raises(ProviderTimeout):
        "".join(router.stream(MESSAGES, provider="fake", model="fake"))
    assert router.usage.calls == []


def test_a_stream_the_founder_stopped_records_what_it_used_as_an_estimate():
    # Before option A this asserted that an abandoned stream records nothing. The owner chose billing (i) for a
    # stopped answer (SIGN-27, 2026-11-19): the tokens the model had used are charged, estimated, because Stop now
    # really stops the model mid-answer. A failed stream (above) is still never recorded.
    router = _router(sarvam=StubSarvam())
    chunks = router.stream(MESSAGES, provider="sarvam", model="sarvam-105b")
    next(chunks)
    chunks.close()
    assert len(router.usage.calls) == 1
    call = router.usage.calls[0]
    assert call.basis == "estimated" and call.kind == "stream" and call.provider == "sarvam"


def test_measured_and_estimated_billable_calls_make_a_mixed_basis():
    router = _router(sarvam=StubSarvam(reported=(100, 10)))
    router.complete(MESSAGES, provider="sarvam", model="sarvam-105b")
    "".join(router.stream(MESSAGES, provider="sarvam", model="sarvam-105b"))
    assert [c.basis for c in router.usage.calls] == ["measured", "estimated"]
    assert router.usage.basis == "mixed"


def test_a_fresh_record_starts_empty():
    router = _router(sarvam=StubSarvam())
    router.complete(MESSAGES, provider="sarvam", model="sarvam-105b")
    record = router.start_usage_record()
    assert isinstance(record, UsageRecord) and record is router.usage
    assert record.calls == [] and record.billable_tokens == 0


def test_billable_cost_is_priced_per_call_and_the_fake_model_costs_nothing():
    router = _router(sarvam=StubSarvam(reported=(1000, 1000)), fake=FakeProvider())
    router.complete(MESSAGES, provider="fake", model="fake")
    assert router.usage.billable_cost_inr == 0
    router.complete(MESSAGES, provider="sarvam", model="sarvam-105b")
    assert router.usage.billable_cost_inr > 0

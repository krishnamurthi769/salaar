"""DEF-CC-018 v0.3 (SIGN-15): only real-provider usage is charged, in provider tokens, once per request.

Before: `_meter` charged the WORD count of the prompt, the answer and the agents, whatever served them, so a run
served wholly by the fake model debited the founder (2,997 and 1,946 tokens in the zero-cost dry runs). Now the
router records what served each call; the pipeline charges only real-provider tokens (measured, or the script-aware
estimate when unreported), records the basis on the ledger row, and writes no row when nothing real served the run.
"""
import uuid

import pytest
from django.contrib.auth import get_user_model

from apps.billing.models import TokenLedger
from apps.billing.services import TokenService
from apps.guardrails.service import GuardService
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.llm.types import Usage
from apps.pipeline.pipeline import ChatPipeline

QUESTION = "Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget and plan 90 days"
SIMPLE = "What is a good pricing strategy for a small bakery?"


class StubSarvam(FakeProvider):
    """Billable by name (it stands in for Sarvam). Completions report fixed usage; a stream reports it only if told."""
    name = "sarvam"

    def __init__(self, *, reported=(50, 5), stream_reported=None):
        super().__init__()
        self.reported = reported
        self.stream_reported = stream_reported
        self.last_stream_usage = None
        self.completions = 0

    def complete(self, messages, *, model, **kwargs):
        completion = super().complete(messages, model=model, **kwargs)
        self.completions += 1
        completion.provider = self.name
        completion.usage = Usage(*self.reported)
        return completion

    def stream(self, messages, *, model, **kwargs):
        # Not FakeProvider.stream: that calls self.complete, which would count as an extra completion here.
        for word in self.reply.split(" "):
            yield word + " "
        if self.stream_reported:
            self.last_stream_usage = Usage(*self.stream_reported)


class MixedRouter(ModelRouter):
    """Agents (completions) served by the fake model, the composer (stream) by the real one."""

    def complete(self, messages, **kwargs):
        kwargs.update(provider="fake", model="fake")
        return super().complete(messages, **kwargs)

    def stream(self, messages, **kwargs):
        kwargs.update(provider="sarvam", model="sarvam-105b")
        return super().stream(messages, **kwargs)


@pytest.fixture
def owner(db):
    account = get_user_model().objects.create_user(email=f"d18-{uuid.uuid4().hex[:8]}@example.com",
                                                   password="x" * 12)
    TokenService.ensure_signup_grant(account)
    return account


def _usage_rows(user):
    return TokenLedger.objects.filter(user=user, reason=TokenLedger.Reason.USAGE)


def _run(router, owner, *, question=QUESTION, agents=True, idem_key=None):
    pipeline = ChatPipeline(guard=GuardService(), router=router, agents_enabled=agents,
                            metering_enabled=True, verify_enabled=False)
    events = list(pipeline.run(question, owner=owner, idem_key=idem_key, skip_clarify=True))
    usage = [data for event, data in events if event == "usage"]
    assert usage, [event for event, _ in events]
    return usage[-1]


@pytest.mark.django_db
def test_a_fully_fake_run_debits_nothing(owner):
    before = TokenService.balance(owner)
    usage = _run(ModelRouter(providers={"fake": FakeProvider()}), owner)
    assert _usage_rows(owner).count() == 0
    assert TokenService.balance(owner) == before
    assert usage["billable_tokens"] == 0
    assert usage["served_providers"] == ["fake"]
    assert usage["actual_cost_inr"] == 0
    assert usage["estimated"] is False


@pytest.mark.django_db
def test_a_run_routed_to_sarvam_but_served_by_the_fake_model_debits_nothing(owner):
    before = TokenService.balance(owner)
    usage = _run(ModelRouter(providers={"sarvam": FakeProvider()}), owner)
    assert _usage_rows(owner).count() == 0 and TokenService.balance(owner) == before
    assert usage["served_providers"] == ["fake"]


@pytest.mark.django_db
def test_a_real_run_debits_exactly_the_reported_tokens(owner):
    stub = StubSarvam(reported=(50, 5), stream_reported=(200, 40))
    before = TokenService.balance(owner)
    usage = _run(ModelRouter(providers={"sarvam": stub}), owner)
    assert stub.completions > 0                                   # the agents ran on the real stub too
    expected = 240 + stub.completions * 55
    [row] = _usage_rows(owner)
    assert -row.delta == expected == usage["billable_tokens"]
    assert row.usage_basis == "measured" and usage["usage_basis"] == "measured" and usage["estimated"] is False
    assert TokenService.balance(owner) == before - expected
    assert usage["served_providers"] == ["sarvam"]
    assert usage["actual_cost_inr"] > 0


@pytest.mark.django_db
def test_a_mixed_run_debits_only_the_real_part(owner):
    router = MixedRouter(providers={"sarvam": StubSarvam(stream_reported=(200, 40)), "fake": FakeProvider()})
    usage = _run(router, owner)
    [row] = _usage_rows(owner)
    assert -row.delta == 240 == usage["billable_tokens"]
    assert usage["served_providers"] == ["fake", "sarvam"]
    assert usage["total"] > usage["billable_tokens"]               # the fake agents' tokens are shown, not charged


@pytest.mark.django_db
def test_a_real_stream_without_reported_usage_is_charged_the_estimate_and_marked(owner):
    router = ModelRouter(providers={"sarvam": StubSarvam(stream_reported=None)})
    usage = _run(router, owner, question=SIMPLE, agents=False)
    [row] = _usage_rows(owner)
    assert -row.delta == usage["billable_tokens"] == router.usage.billable_tokens > 0
    assert row.usage_basis == "estimated" and usage["estimated"] is True


@pytest.mark.django_db
def test_the_same_idem_key_in_the_pipeline_charges_once(owner):
    for _ in range(2):
        _run(ModelRouter(providers={"sarvam": StubSarvam(stream_reported=(200, 40))}), owner,
             question=SIMPLE, agents=False, idem_key="k-same")
    [row] = _usage_rows(owner)
    assert row.idem_key == "usage:k-same" and row.delta == -240


# ------------------------------------------------------------------ amendment 2: the endpoint, same key twice
def _post(client, key):
    return client.post("/v1/chat", {"message": QUESTION, "idempotency_key": key}, format="json",
                       HTTP_ACCEPT="text/event-stream")


def _drain(response):
    return b"".join(x if isinstance(x, bytes) else x.encode() for x in response.streaming_content)


@pytest.mark.django_db
@pytest.mark.parametrize("served, expected_rows", [("real", 1), ("fake", 0)])
def test_the_same_request_key_posted_twice_is_charged_at_most_once(monkeypatch, served, expected_rows):
    from tests.scenarios.harness import give_tokens, sign_up
    convo = sign_up(email=f"d18-endpoint-{served}-{uuid.uuid4().hex[:6]}@example.com")
    give_tokens(convo, amount=50_000)
    user = get_user_model().objects.get(email=convo.email)
    provider = StubSarvam(stream_reported=(200, 40)) if served == "real" else FakeProvider()
    monkeypatch.setattr("apps.pipeline.views.get_pipeline", lambda: ChatPipeline(
        router=ModelRouter(providers={"sarvam": provider}), agents_enabled=False, metering_enabled=True))
    before = TokenService.balance(user)
    key = uuid.uuid4().hex

    first = _post(convo.client, key)
    assert first.status_code == 200
    _drain(first)
    second = _post(convo.client, key)
    if second.status_code == 200:
        _drain(second)

    rows = _usage_rows(user)
    assert rows.count() == expected_rows
    assert TokenService.balance(user) == before - (240 if served == "real" else 0)
    if expected_rows:
        assert rows.get().idem_key == f"usage:{key}"

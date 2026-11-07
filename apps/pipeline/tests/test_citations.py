"""The Phase 3 exit criterion, second half: every answer cites sources with an as-of."""
import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from apps.guardrails.service import GuardService
from apps.knowledge.ingestion import ingest_document
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline.pipeline import ChatPipeline

QUESTION = (
    "Analyse the market for a food delivery startup in Hyderabad with a 5 lakh budget "
    "and give me a 90 day plan"
)


@pytest.fixture
def owner(db):
    from apps.billing.services import TokenService

    account = get_user_model().objects.create_user(email="cite@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(account)
    return account


@pytest.mark.django_db
def test_stream_emits_citations_and_an_as_of_label(owner):
    ingest_document(
        owner=owner, title="Food delivery unit economics",
        text="A cloud kitchen spends thirty percent of revenue on delivery and packaging.",
        source="food.md", source_date=timezone.now(),
    )
    pipeline = ChatPipeline(guard=GuardService(), router=ModelRouter(providers={"fake": FakeProvider()}))
    events = list(pipeline.run(QUESTION, owner=owner))

    kinds = [e for e, _ in events]
    assert "citation" in kinds
    citation = next(data for event, data in events if event == "citation")
    assert citation["title"] == "Food delivery unit economics"
    assert citation["as_of"]

    done = next(data for event, data in events if event == "done")
    assert done["as_of"]
    assert done["citations"] and done["citations"][0]["source_ref"] == "food.md"


@pytest.mark.django_db
def test_an_answer_with_no_matching_sources_says_so(owner):
    pipeline = ChatPipeline(guard=GuardService(), router=ModelRouter(providers={"fake": FakeProvider()}))
    events = list(pipeline.run(QUESTION, owner=owner))
    citation = next(data for event, data in events if event == "citation")
    assert citation.get("none") is True
    done = next(data for event, data in events if event == "done")
    assert done["as_of"] is None and done["citations"] == []


@pytest.mark.django_db
def test_evidence_is_put_in_front_of_the_model(owner):
    ingest_document(
        owner=owner, title="Hyderabad EV service market",
        text="Seven operators serve the city and six sell vehicles rather than service.",
        source="ev.md", source_date=timezone.now(),
    )

    class RecordingProvider(FakeProvider):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            self.seen = []

        def stream(self, messages, **kwargs):
            self.seen.extend(m.content for m in messages)
            yield from super().stream(messages, **kwargs)

    provider = RecordingProvider()
    pipeline = ChatPipeline(guard=GuardService(), router=ModelRouter(providers={"fake": provider}))
    list(pipeline.run("Analyse the EV servicing market in Hyderabad", owner=owner))
    prompt = " ".join(provider.seen)
    assert "Seven operators serve the city" in prompt
    assert "as of" in prompt


@pytest.mark.django_db
def test_chat_endpoint_streams_citations(api_client, owner):
    ingest_document(
        owner=owner, title="EV market", text="Demand for EV servicing in Hyderabad is rising.",
        source="ev.md", source_date=timezone.now(),
    )
    token = api_client.post("/v1/auth/login",
                            {"email": owner.email, "password": "x" * 12}, format="json").json()["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    response = api_client.post(reverse("chat"), {"message": QUESTION}, format="json")
    body = b"".join(response.streaming_content).decode()
    assert "event: citation" in body
    assert '"as_of"' in body

"""A full chat turn is persisted, including the freshness label and citations."""
import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from apps.conversations.models import Conversation
from apps.knowledge.ingestion import ingest_document

PASSWORD = "correct-horse-battery-staple-42"
QUESTION = "Analyse the EV servicing market in Hyderabad with a 5 lakh budget"


@pytest.fixture
def owner(db):
    from apps.billing.services import TokenService

    account = get_user_model().objects.create_user(email="persist@example.com", password=PASSWORD)
    TokenService.ensure_signup_grant(account)
    return account


@pytest.fixture
def client_with_token(api_client, owner):
    token = api_client.post("/v1/auth/login",
                            {"email": owner.email, "password": PASSWORD}, format="json").json()["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return api_client


def _stream(response) -> str:
    return b"".join(response.streaming_content).decode()


@pytest.mark.django_db
def test_a_turn_is_persisted_with_its_citations_and_as_of(client_with_token, owner):
    ingest_document(owner=owner, title="EV market",
                    text="Demand for EV servicing in Hyderabad is rising.",
                    source="ev.md", source_date=timezone.now())

    body = _stream(client_with_token.post(reverse("chat"), {"message": QUESTION}, format="json"))
    assert "event: conversation" in body

    conversation = Conversation.objects.get(user=owner)
    messages = list(conversation.messages.order_by("seq"))
    assert [m.role for m in messages] == ["user", "assistant"]
    assert messages[0].content == QUESTION
    assert messages[1].content.strip()
    assert messages[1].as_of is not None
    assert messages[1].citations and messages[1].citations[0]["source_ref"] == "ev.md"


@pytest.mark.django_db
def test_a_second_turn_appends_to_the_same_conversation(client_with_token, owner):
    first = _stream(client_with_token.post(reverse("chat"), {"message": QUESTION}, format="json"))
    conversation_id = Conversation.objects.get(user=owner).id

    second = _stream(client_with_token.post(
        reverse("chat"),
        {"message": "Now give me a 90 day plan", "conversation_id": str(conversation_id)},
        format="json",
    ))
    assert str(conversation_id) in second

    conversation = Conversation.objects.get(user=owner)
    assert conversation.messages.count() == 4
    assert list(conversation.messages.order_by("seq").values_list("seq", flat=True)) == [1, 2, 3, 4]
    assert first  # the first turn produced output too


@pytest.mark.django_db
def test_a_refusal_is_not_persisted_as_an_answer(client_with_token, owner):
    _stream(client_with_token.post(reverse("chat"), {"message": "Who won the IPL?"}, format="json"))
    conversation = Conversation.objects.filter(user=owner).first()
    # The user's turn is recorded; there is no assistant answer to record.
    assert conversation is None or conversation.messages.filter(role="assistant").count() == 0

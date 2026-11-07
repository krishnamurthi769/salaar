"""The Phase 6 exit criterion, first half: history is correct on reload."""
import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.conversations.models import Conversation
from apps.conversations.services import append_message, ensure_conversation, title_from

PASSWORD = "correct-horse-battery-staple-42"


@pytest.fixture
def owner(db):
    from apps.billing.services import TokenService

    account = get_user_model().objects.create_user(email="hist@example.com", password=PASSWORD)
    TokenService.ensure_signup_grant(account)
    return account


@pytest.mark.django_db
def test_sequence_numbers_are_gap_free_and_ordered(owner):
    conversation = ensure_conversation(user=owner, opening_message="hello")
    for i in range(5):
        append_message(conversation=conversation, role="user", content=f"m{i}")
    seqs = list(conversation.messages.order_by("seq").values_list("seq", flat=True))
    assert seqs == [1, 2, 3, 4, 5]


@pytest.mark.django_db
def test_a_title_is_derived_from_the_opening_message(owner):
    conversation = ensure_conversation(
        user=owner, opening_message="Analyse the EV servicing market in Hyderabad"
    )
    assert conversation.title.startswith("Analyse the EV servicing market")
    assert len(title_from("x" * 400)) == 201  # truncated with an ellipsis


@pytest.mark.django_db
def test_another_users_conversation_id_is_ignored_not_leaked(owner):
    from django.contrib.auth import get_user_model as gum

    stranger = gum().objects.create_user(email="stranger@example.com", password=PASSWORD)
    theirs = Conversation.objects.create(user=stranger, title="Private")

    mine = ensure_conversation(user=owner, conversation_id=theirs.id, opening_message="hi")
    assert mine.user == owner
    assert mine.id != theirs.id


@pytest.mark.django_db
def test_the_transcript_reloads_in_the_same_order(api_client, owner):
    conversation = ensure_conversation(user=owner, opening_message="q")
    append_message(conversation=conversation, role="user", content="first")
    append_message(conversation=conversation, role="assistant", content="second")
    append_message(conversation=conversation, role="user", content="third")

    token = api_client.post("/v1/auth/login",
                            {"email": owner.email, "password": PASSWORD}, format="json").json()["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    body = api_client.get(reverse("conversation-detail", args=[conversation.id])).json()
    assert [m["content"] for m in body["messages"]] == ["first", "second", "third"]
    assert [m["seq"] for m in body["messages"]] == [1, 2, 3]


@pytest.mark.django_db
def test_the_list_shows_only_your_conversations(api_client, owner):
    from django.contrib.auth import get_user_model as gum

    stranger = gum().objects.create_user(email="stranger2@example.com", password=PASSWORD)
    Conversation.objects.create(user=stranger, title="Not mine")
    Conversation.objects.create(user=owner, title="Mine")

    token = api_client.post("/v1/auth/login",
                            {"email": owner.email, "password": PASSWORD}, format="json").json()["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    titles = [c["title"] for c in api_client.get(reverse("conversation-list")).json()["results"]]
    assert titles == ["Mine"]


@pytest.mark.django_db
def test_history_requires_authentication(api_client):
    assert api_client.get(reverse("conversation-list")).status_code == 401


@pytest.mark.django_db
def test_conversation_rename_pin_and_delete(api_client, owner):
    conversation = ensure_conversation(user=owner, opening_message="Initial title")
    token = api_client.post("/v1/auth/login",
                            {"email": owner.email, "password": PASSWORD}, format="json").json()["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    detail_url = reverse("conversation-detail", args=[conversation.id])

    # Rename and pin
    patch_resp = api_client.patch(detail_url, {"title": "Renamed Founder Chat", "pinned": True}, format="json")
    assert patch_resp.status_code == 200
    conversation.refresh_from_db()
    assert conversation.title == "Renamed Founder Chat"
    assert conversation.pinned is True

    # Delete
    del_resp = api_client.delete(detail_url)
    assert del_resp.status_code == 204
    assert not Conversation.objects.filter(id=conversation.id).exists()

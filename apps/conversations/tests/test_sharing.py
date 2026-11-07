"""The whole conversation, as a document and as a link.

The export used to send only the last answer. A founder who spent twenty turns working out
whether to open a second counter wants the working, not the final paragraph.

The link has its own rules: unguessable, revocable, read-only, and it must not leak anything
beyond the transcript.
"""
from __future__ import annotations

import pytest

from apps.conversations.models import Conversation, ConversationShare, Message
from apps.conversations.sharing import transcript_markdown

pytestmark = pytest.mark.django_db


@pytest.fixture
def thread(user):
    conversation = Conversation.objects.create(user=user, title="Second outlet?")
    Message.objects.create(conversation=conversation, role="user", seq=1,
                           content="I run a tea stall in Warangal with four staff.")
    Message.objects.create(conversation=conversation, role="assistant", seq=2,
                           content="## What it costs\n\n- **Rent** — ₹8,000")
    Message.objects.create(conversation=conversation, role="user", seq=3,
                           content="What about a second counter?")
    Message.objects.create(conversation=conversation, role="assistant", seq=4,
                           content="## The number that decides it\n\n120 cups a day.")
    return conversation


class TestTheWholeThread:
    def test_every_turn_is_in_the_transcript(self, thread):
        """Not just the last answer — the whole working."""
        markdown = transcript_markdown(thread)
        assert "tea stall in Warangal" in markdown
        assert "What about a second counter?" in markdown
        assert "120 cups a day" in markdown
        assert "₹8,000" in markdown

    def test_the_users_turns_become_headings(self, thread):
        """So the document has structure a reader can follow."""
        markdown = transcript_markdown(thread)
        assert "## 1. I run a tea stall" in markdown
        assert "## 2. What about a second counter?" in markdown

    def test_the_export_returns_a_pdf(self, auth_client, thread):
        response = auth_client.post(
            f"/v1/conversations/{thread.id}/export", {"theme": "arch"}, format="json")
        assert response.status_code == 200
        assert response.content[:4] == b"%PDF"
        assert len(response.content) > 4000

    def test_the_export_returns_markdown(self, auth_client, thread):
        response = auth_client.post(
            f"/v1/conversations/{thread.id}/export", {"format": "markdown"}, format="json")
        assert response.status_code == 200
        assert "text/markdown" in response["Content-Type"]
        assert "## 1. I run a tea stall" in response.content.decode("utf-8")

    def test_the_export_returns_json(self, auth_client, thread):
        response = auth_client.post(
            f"/v1/conversations/{thread.id}/export", {"format": "json"}, format="json")
        assert response.status_code == 200
        data = response.json()
        assert data["title"] == "Second outlet?"
        assert data["message_count"] == 4
        assert len(data["messages"]) == 4
        assert data["messages"][0]["content"] == "I run a tea stall in Warangal with four staff."

    def test_an_empty_conversation_is_refused_clearly(self, auth_client, user):
        empty = Conversation.objects.create(user=user, title="Nothing")
        response = auth_client.post(f"/v1/conversations/{empty.id}/export", {}, format="json")
        assert response.status_code == 400
        assert response.json()["code"] == "empty_conversation"

    def test_someone_elses_conversation_cannot_be_exported(self, auth_client, thread):
        from apps.accounts.models import User

        other = User.objects.create_user(email="other@example.com",
                                         password="correct-horse-battery-staple-42")
        conversation = Conversation.objects.create(user=other, title="Theirs")
        Message.objects.create(conversation=conversation, role="user", seq=1, content="x")
        response = auth_client.post(f"/v1/conversations/{conversation.id}/export",
                                    {}, format="json")
        assert response.status_code == 404


class TestTheLink:
    def test_a_share_creates_an_unguessable_token(self, auth_client, thread):
        response = auth_client.post(f"/v1/conversations/{thread.id}/share", {}, format="json")
        assert response.status_code == 201
        token = response.json()["token"]
        assert len(token) >= 32, "a short token is a guessable one"

    def test_the_link_reads_without_an_account(self, client, auth_client, thread):
        token = auth_client.post(
            f"/v1/conversations/{thread.id}/share", {}, format="json").json()["token"]
        # a fresh, unauthenticated client
        response = client.get(f"/v1/s/{token}")
        assert response.status_code == 200
        body = response.json()
        assert len(body["messages"]) == 4
        assert body["messages"][0]["role"] == "user"

    def test_it_leaks_nothing_but_the_transcript(self, auth_client, thread):
        token = auth_client.post(
            f"/v1/conversations/{thread.id}/share", {}, format="json").json()["token"]
        from rest_framework.test import APIClient

        body = APIClient().get(f"/v1/s/{token}").json()
        assert set(body) == {"title", "created_at", "messages"}, (
            f"the shared view exposes more than the transcript: {sorted(body)}"
        )
        for message in body["messages"]:
            assert set(message) == {"role", "content", "created_at"}

    def test_revoking_stops_it_working(self, auth_client, thread):
        token = auth_client.post(
            f"/v1/conversations/{thread.id}/share", {}, format="json").json()["token"]
        auth_client.delete(f"/v1/conversations/{thread.id}/share",
                           {"token": token}, format="json")
        from rest_framework.test import APIClient

        assert APIClient().get(f"/v1/s/{token}").status_code == 404

    def test_an_unknown_token_is_a_404_not_a_crash(self, client):
        assert client.get("/v1/s/not-a-real-token").status_code == 404

    def test_a_conversation_with_no_answer_cannot_be_shared(self, auth_client, user):
        empty = Conversation.objects.create(user=user, title="Nothing")
        Message.objects.create(conversation=empty, role="user", seq=1, content="hi")
        response = auth_client.post(f"/v1/conversations/{empty.id}/share", {}, format="json")
        assert response.status_code == 400
        assert response.json()["code"] == "nothing_to_share"

    def test_viewing_is_counted(self, auth_client, thread):
        """The owner should be able to tell whether a link was ever opened."""
        token = auth_client.post(
            f"/v1/conversations/{thread.id}/share", {}, format="json").json()["token"]
        from rest_framework.test import APIClient

        APIClient().get(f"/v1/s/{token}")
        share = ConversationShare.objects.get(token=token)
        assert share.view_count == 1

"""Tests asserting strict cross-user conversation isolation within the same organisation (DEF-001, DEF-007)."""
from __future__ import annotations

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.conversations.models import Conversation, ConversationAttachment, Message
from apps.organisations.models import Membership, Organization

pytestmark = pytest.mark.django_db


@pytest.fixture
def org_and_members():
    org = Organization.objects.create(name="Founder Studio", slug="founder-studio")
    user_a = User.objects.create_user(email="alice@founder.org", password="test-password-123")
    user_b = User.objects.create_user(email="bob@founder.org", password="test-password-123")
    Membership.objects.create(organization=org, user=user_a, role=Organization.Role.MEMBER)
    Membership.objects.create(organization=org, user=user_b, role=Organization.Role.MEMBER)

    conv_a = Conversation.objects.create(
        user=user_a,
        organization=org,
        title="Confidential Pitch & Financial Plan",
    )
    Message.objects.create(
        conversation=conv_a, role="user", seq=1, content="Draft secret expansion strategy."
    )
    Message.objects.create(
        conversation=conv_a, role="assistant", seq=2, content="Strategy: Focus on Hyderabad cloud kitchen."
    )

    fake_file = SimpleUploadedFile("secret_financials.pdf", b"%PDF-1.4 secret data", content_type="application/pdf")
    attachment_a = ConversationAttachment.objects.create(
        user=user_a,
        organization=org,
        filename="secret_financials.pdf",
        content_type="application/pdf",
        file_size=len(b"%PDF-1.4 secret data"),
        file=fake_file,
    )

    client_b = APIClient()
    client_b.force_authenticate(user=user_b)

    return {
        "org": org,
        "user_a": user_a,
        "user_b": user_b,
        "conv_a": conv_a,
        "attachment_a": attachment_a,
        "client_b": client_b,
    }


def test_member_cannot_list_colleague_conversation(org_and_members):
    """Member B must not see Member A's conversation in the list view (DEF-001)."""
    client = org_and_members["client_b"]
    conv_a = org_and_members["conv_a"]

    response = client.get("/v1/conversations")
    assert response.status_code == 200
    data = response.json()
    items = data.get("results", data) if isinstance(data, dict) else data
    ids = [str(item["id"]) for item in items]
    assert str(conv_a.id) not in ids


def test_member_cannot_read_colleague_conversation(org_and_members):
    """Member B must receive 404 when attempting to GET Member A's conversation (DEF-001)."""
    client = org_and_members["client_b"]
    conv_a = org_and_members["conv_a"]

    response = client.get(f"/v1/conversations/{conv_a.id}")
    assert response.status_code == 404


def test_member_cannot_patch_colleague_conversation(org_and_members):
    """Member B must receive 404 when attempting to rename Member A's conversation (DEF-001)."""
    client = org_and_members["client_b"]
    conv_a = org_and_members["conv_a"]

    response = client.patch(
        f"/v1/conversations/{conv_a.id}",
        {"title": "Hacked Title"},
        format="json",
    )
    assert response.status_code == 404
    conv_a.refresh_from_db()
    assert conv_a.title == "Confidential Pitch & Financial Plan"


def test_member_cannot_delete_colleague_conversation(org_and_members):
    """Member B must receive 404 when attempting to DELETE Member A's conversation (DEF-001)."""
    client = org_and_members["client_b"]
    conv_a = org_and_members["conv_a"]

    response = client.delete(f"/v1/conversations/{conv_a.id}")
    assert response.status_code == 404
    assert Conversation.objects.filter(id=conv_a.id).exists()


def test_share_token_still_grants_read_only_access(org_and_members):
    """Cross-user access occurs strictly through ConversationShare tokens, read-only (DEF-001)."""
    conv_a = org_and_members["conv_a"]
    user_a = org_and_members["user_a"]

    client_a = APIClient()
    client_a.force_authenticate(user=user_a)

    share_resp = client_a.post(f"/v1/conversations/{conv_a.id}/share", {"label": "For Partner"}, format="json")
    assert share_resp.status_code == 201
    token = share_resp.json()["token"]

    anon_client = APIClient()
    read_resp = anon_client.get(f"/v1/s/{token}")
    assert read_resp.status_code == 200
    assert "Draft secret expansion strategy" in str(read_resp.json())

    # Write operations to share tokens are forbidden (405 Method Not Allowed)
    write_resp = anon_client.post(f"/v1/s/{token}", {"content": "Injected turn"}, format="json")
    assert write_resp.status_code in (403, 404, 405)


def test_member_cannot_download_colleague_attachment(org_and_members):
    """Member B must receive 404 when attempting to download Member A's attachment (DEF-001, DEF-007)."""
    client = org_and_members["client_b"]
    attachment_a = org_and_members["attachment_a"]

    response = client.get(f"/v1/attachments/{attachment_a.id}/file")
    assert response.status_code == 404

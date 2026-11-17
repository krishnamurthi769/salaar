"""DEF-001 (spec v0.3 §9.2, §10, SIGN-17): sharing is explicit, revocable and expiring.

A link is made only by the owner's request, for their own conversation. It stops working the moment it is revoked.
It expires: 30 days unless the owner chooses a length from 1 to 90 days; a request over 90 is refused, not clipped.
Links made before this change get the same 30-day expiry, counted from when they were made.
"""
import uuid
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.utils import timezone
from rest_framework.test import APIClient

from apps.conversations.models import Conversation, ConversationShare, Message

pytestmark = pytest.mark.django_db


def _user(tag):
    return get_user_model().objects.create_user(email=f"{tag}-{uuid.uuid4().hex[:6]}@example.com", password="x" * 12)


@pytest.fixture
def owner_conv():
    owner = _user("owner")
    conv = Conversation.objects.create(user=owner, title="Shared plan")
    Message.objects.create(conversation=conv, role="user", content="What is the rent?", seq=1)
    Message.objects.create(conversation=conv, role="assistant", content="Rs 18,000.", seq=2)
    client = APIClient()
    client.force_authenticate(owner)
    return owner, conv, client


def _create(client, conv, **body):
    return client.post(f"/v1/conversations/{conv.id}/share", body, format="json")


def test_a_new_link_expires_in_30_days_by_default(owner_conv):
    _, conv, client = owner_conv
    before = timezone.now()
    resp = _create(client, conv)
    assert resp.status_code == 201
    share = ConversationShare.objects.get(token=resp.json()["token"])
    assert before + timedelta(days=30) - timedelta(minutes=1) <= share.expires_at <= timezone.now() + timedelta(days=30)
    assert resp.json()["expires_at"] == share.expires_at.isoformat()


@pytest.mark.parametrize("days", [1, 7, 90])
def test_the_owner_may_choose_a_length_from_1_to_90_days(owner_conv, days):
    _, conv, client = owner_conv
    resp = _create(client, conv, expires_in_days=days)
    assert resp.status_code == 201
    share = ConversationShare.objects.get(token=resp.json()["token"])
    assert abs((share.expires_at - timezone.now()) - timedelta(days=days)) < timedelta(minutes=1)


@pytest.mark.parametrize("days", [91, 365, 0, -1, "ten", 7.5])
def test_a_length_outside_1_to_90_days_is_refused_not_clipped(owner_conv, days):
    _, conv, client = owner_conv
    resp = _create(client, conv, expires_in_days=days)
    assert resp.status_code == 400
    assert resp.json()["code"] == "invalid_expiry"
    assert not ConversationShare.objects.filter(conversation=conv).exists()


def test_a_revoked_share_link_stops_working_immediately(owner_conv):
    _, conv, client = owner_conv
    token = _create(client, conv).json()["token"]
    public = APIClient()
    assert public.get(f"/v1/s/{token}").status_code == 200
    assert client.delete(f"/v1/conversations/{conv.id}/share?token={token}").status_code == 200
    assert public.get(f"/v1/s/{token}").status_code == 404           # the very next request, no grace period
    assert client.get(f"/v1/conversations/{conv.id}").status_code == 200   # the owner keeps their conversation


def test_an_expired_link_stops_working(owner_conv):
    _, conv, client = owner_conv
    token = _create(client, conv, expires_in_days=1).json()["token"]
    ConversationShare.objects.filter(token=token).update(expires_at=timezone.now() - timedelta(seconds=1))
    resp = APIClient().get(f"/v1/s/{token}")
    assert resp.status_code == 404 and "Rs 18,000" not in resp.content.decode()


def test_the_link_list_shows_each_links_expiry(owner_conv):
    _, conv, client = owner_conv
    _create(client, conv, expires_in_days=7)
    [entry] = client.get(f"/v1/conversations/{conv.id}/share").json()["shares"]
    assert entry["expires_at"] and entry["live"] is True


def test_a_colleague_cannot_create_list_or_revoke_a_share_of_another_members_conversation(owner_conv):
    from apps.organisations.models import Membership, Organization
    owner, conv, client = owner_conv
    org = Organization.objects.create(name="Studio", slug=f"studio-{uuid.uuid4().hex[:6]}")
    colleague = _user("colleague")
    Membership.objects.create(organization=org, user=owner, role=Organization.Role.OWNER)
    Membership.objects.create(organization=org, user=colleague, role=Organization.Role.MEMBER)
    Conversation.objects.filter(pk=conv.pk).update(organization=org)
    token = _create(client, conv).json()["token"]
    other = APIClient()
    other.force_authenticate(colleague)
    q = f"?organization={org.id}"
    assert other.post(f"/v1/conversations/{conv.id}/share{q}", {}, format="json").status_code == 404
    assert other.get(f"/v1/conversations/{conv.id}/share{q}").status_code == 404
    assert other.delete(f"/v1/conversations/{conv.id}/share{q}&token={token}").status_code == 404
    assert ConversationShare.objects.filter(conversation=conv).count() == 1
    assert ConversationShare.objects.get(token=token).revoked_at is None


@pytest.mark.django_db(transaction=True)
def test_the_migration_gives_existing_links_a_30_day_expiry_forwards_and_back():
    from django.core.management import call_command
    from django.db.migrations.executor import MigrationExecutor
    before, after = ("conversations", "0005_conversationattachment_segments"), ("conversations", "0006_share_link_expiry")
    try:
        MigrationExecutor(connection).migrate([before])
        old_apps = MigrationExecutor(connection).loader.project_state([before]).apps
        User = old_apps.get_model(*__import__("django.conf").conf.settings.AUTH_USER_MODEL.split("."))
        Conv = old_apps.get_model("conversations", "Conversation")
        Share = old_apps.get_model("conversations", "ConversationShare")
        user = User.objects.create(email="share-migrate@example.com", password="x")
        conv = Conv.objects.create(user_id=user.pk, title="t")
        long_ago = timezone.now() - timedelta(days=45)
        recent = timezone.now() - timedelta(days=2)
        old = Share.objects.create(conversation_id=conv.pk, token="old-token")
        new = Share.objects.create(conversation_id=conv.pk, token="new-token")
        chosen = Share.objects.create(conversation_id=conv.pk, token="chosen-token",
                                      expires_at=timezone.now() + timedelta(days=3))
        Share.objects.filter(pk=old.pk).update(created_at=long_ago)
        Share.objects.filter(pk=new.pk).update(created_at=recent)
        MigrationExecutor(connection).migrate([after])
        got = {s.token: s for s in ConversationShare.objects.all()}
        assert got["old-token"].expires_at == long_ago + timedelta(days=30)
        assert got["old-token"].is_live is False                   # made 45 days ago: already expired
        assert got["new-token"].expires_at == recent + timedelta(days=30)
        assert got["new-token"].is_live is True
        assert abs(got["chosen-token"].expires_at - (timezone.now() + timedelta(days=3))) < timedelta(minutes=1)
        MigrationExecutor(connection).migrate([before])            # backwards: nothing to undo, nothing breaks
    finally:
        call_command("migrate", verbosity=0)

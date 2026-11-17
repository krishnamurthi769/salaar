"""DEF-001 v0.3 (SIGN-17): every share link expires, including the ones made before expiry existed.

A link with no expiry gets created_at + 30 days. One made more than 30 days ago is therefore already expired: there
are no deployed users (owner, 2026-11-16), so nothing real is cut off. Links that already carry an expiry keep it.
No schema change; reversing leaves the expiries in place, since a later expiry is harmless and nothing reads its
absence.
"""
from datetime import timedelta

from django.db import migrations

EXPIRY_DAYS = 30


def expire_existing_links(apps, schema_editor):
    Share = apps.get_model("conversations", "ConversationShare")
    for share in Share.objects.filter(expires_at__isnull=True).only("id", "created_at"):
        Share.objects.filter(pk=share.pk).update(expires_at=share.created_at + timedelta(days=EXPIRY_DAYS))


class Migration(migrations.Migration):

    dependencies = [
        ("conversations", "0005_conversationattachment_segments"),
    ]

    operations = [
        migrations.RunPython(expire_existing_links, migrations.RunPython.noop),
    ]

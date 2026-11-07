"""Give every existing row an organisation.

Nullable FKs are how a tenant retrofit goes wrong: the column is added, the code starts
filtering on it, and every pre-existing row silently disappears. This fills them in before
anything reads them.

One organisation is created per distinct owner, named after the person, and every row that
owner had is attached to it. Nobody loses data and nobody gains access to anyone else's.
"""
from django.db import migrations


def backfill(apps, schema_editor):
    Organization = apps.get_model("organisations", "Organization")
    Membership = apps.get_model("organisations", "Membership")
    User = apps.get_model("accounts", "User")

    targets = [
        ("knowledge", "Document"),
        ("knowledge", "KnowledgeSource"),
        ("conversations", "Conversation"),
        ("routines", "Routine"),
        ("agents", "AgentRun"),
        ("billing", "TokenLedger"),
    ]

    for user in User.objects.all():
        label = (getattr(user, "full_name", "") or user.email or "My business")
        name = label.split("@")[0].strip() or "My business"
        organization = Organization.objects.create(name=name[:200])
        Membership.objects.create(organization=organization, user=user, role="owner")

        for app_label, model_name in targets:
            model = apps.get_model(app_label, model_name)
            model.objects.filter(owner=user, organization__isnull=True).update(
                organization=organization
            )


def unbackfill(apps, schema_editor):
    """Leave the organisations in place. Removing them would destroy the boundary, and a
    reverse migration that deletes tenant data is not a migration anyone should run."""
    return


class Migration(migrations.Migration):
    dependencies = [
        ("organisations", "0001_initial"),
        ("knowledge", "0007_document_organization_knowledgesource_organization"),
        ("conversations", "0003_conversation_organization"),
        ("routines", "0003_routine_organization"),
        ("agents", "0007_agentrun_organization"),
        ("billing", "0004_tokenledger_organization"),
    ]

    operations = [migrations.RunPython(backfill, unbackfill)]

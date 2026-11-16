"""DEF-CC-018 v0.3 amendment 1 (SIGN-15): every ledger row records how its token count was made.

Existing rows: grants, purchases, refunds and adjustments are exact amounts, so `measured`. Past USAGE rows were
counted in words, by a method this field cannot vouch for, so they are marked `unknown`: never a guessed value.
No `delta` or `balance_after` is changed.
"""
from django.db import migrations, models


def mark_past_usage_unknown(apps, schema_editor):
    Ledger = apps.get_model("billing", "TokenLedger")
    Ledger.objects.filter(reason="usage").update(usage_basis="unknown")


class Migration(migrations.Migration):

    dependencies = [
        ("billing", "0006_ledger_seq"),
    ]

    operations = [
        migrations.AddField(
            model_name="tokenledger",
            name="usage_basis",
            field=models.CharField(
                choices=[("measured", "Measured"), ("estimated", "Estimated"), ("mixed", "Mixed"),
                         ("unknown", "Unknown")],
                default="measured", max_length=10),
        ),
        migrations.RunPython(mark_past_usage_unknown, migrations.RunPython.noop),
    ]

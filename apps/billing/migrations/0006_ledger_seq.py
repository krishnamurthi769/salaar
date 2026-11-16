"""FLAKY-01 v0.3 (SIGN-14): a per-user `seq` on every ledger row.

Add the column nullable, backfill it, then make it required and unique per user. The backfill orders each user's rows
by `created_at`; rows that share a timestamp are put in order by the balance chain (the next row is the one whose
`balance_after - delta` equals the previous `balance_after`). A user whose chain does not reconcile is REPORTED, not
silently fixed: no stored `delta` or `balance_after` is changed (spec §2, §5).
"""
import logging

from django.conf import settings
from django.db import migrations, models

logger = logging.getLogger("salaar.billing")


def order_rows(rows):
    """Order one user's rows. Returns (ordered rows, reconciled?). Pure, so it is tested directly."""
    rows = sorted(rows, key=lambda r: r.created_at)
    ordered, previous, reconciled = [], 0, True
    i = 0
    while i < len(rows):
        group = [r for r in rows[i:] if r.created_at == rows[i].created_at]
        i += len(group)
        remaining = list(group)
        while remaining:
            fits = [r for r in remaining if r.balance_after - r.delta == previous]
            if fits:
                pick = fits[0]
            else:
                reconciled = False
                pick = min(remaining, key=lambda r: str(r.id))
            ordered.append(pick)
            previous = pick.balance_after
            remaining.remove(pick)
    return ordered, reconciled


def backfill_seq(apps, schema_editor):
    TokenLedger = apps.get_model("billing", "TokenLedger")
    users = TokenLedger.objects.values_list("user_id", flat=True).distinct()
    unreconciled = []
    for user_id in users:
        rows = list(TokenLedger.objects.filter(user_id=user_id))
        ordered, reconciled = order_rows(rows)
        for seq, row in enumerate(ordered, start=1):
            TokenLedger.objects.filter(pk=row.pk).update(seq=seq)
        if not reconciled:
            unreconciled.append(str(user_id))
    if unreconciled:
        message = (f"FLAKY-01 backfill: {len(unreconciled)} user(s) whose ledger chain does not reconcile; "
                   f"ordered by time, not corrected: {', '.join(unreconciled[:20])}")
        logger.warning(message, extra={"event": "ledger_backfill_unreconciled", "count": len(unreconciled)})
        print(message)


class Migration(migrations.Migration):

    dependencies = [
        ("agents", "0011_remove_memoryentry_unique_memory_key_and_more"),
        ("billing", "0005_token_ledger_idempotency"),
        ("organisations", "0002_backfill_organizations"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="tokenledger",
            name="seq",
            field=models.PositiveBigIntegerField(null=True),
        ),
        migrations.RunPython(backfill_seq, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="tokenledger",
            name="seq",
            field=models.PositiveBigIntegerField(),
        ),
        migrations.AlterModelOptions(
            name="tokenledger",
            options={"ordering": ("-seq",)},
        ),
        migrations.RemoveIndex(
            model_name="tokenledger",
            name="billing_tok_user_id_a31f23_idx",
        ),
        migrations.AddIndex(
            model_name="tokenledger",
            index=models.Index(fields=["user", "-seq"], name="billing_ledger_user_seq_idx"),
        ),
        migrations.AddConstraint(
            model_name="tokenledger",
            constraint=models.UniqueConstraint(fields=("user", "seq"), name="unique_ledger_seq_per_user"),
        ),
    ]

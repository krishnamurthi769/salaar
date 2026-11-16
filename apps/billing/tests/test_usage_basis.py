"""DEF-CC-018 v0.3 amendment 1 (SIGN-15): every ledger row says how its count was made.

`usage_basis` is `measured` (the provider reported the tokens, or the row is an exact grant), `estimated` (the
script-aware estimate), `mixed` (some of each), or `unknown` (usage written before this field existed; never guessed).
"""
import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection

from apps.billing.models import TokenLedger
from apps.billing.services import TokenService


def _user(tag):
    return get_user_model().objects.create_user(email=f"basis-{tag}@example.com", password="x")


@pytest.mark.django_db
@pytest.mark.parametrize("basis", ["measured", "estimated", "mixed"])
def test_a_charge_records_its_basis(basis):
    user = _user(basis)
    TokenService.grant(user, tokens=1000, reason=TokenLedger.Reason.SIGNUP_GRANT)
    row = TokenService.charge(user, tokens=40, note="chat", usage_basis=basis)
    assert row.usage_basis == basis
    assert TokenLedger.objects.get(pk=row.pk).usage_basis == basis


@pytest.mark.django_db
def test_a_charge_that_does_not_say_is_unknown_and_a_grant_is_measured():
    user = _user("default")
    grant = TokenService.grant(user, tokens=1000, reason=TokenLedger.Reason.SIGNUP_GRANT)
    charge = TokenService.charge(user, tokens=10)
    assert grant.usage_basis == "measured"
    assert charge.usage_basis == "unknown"


@pytest.mark.django_db
def test_an_invalid_basis_is_refused_and_nothing_is_written():
    user = _user("invalid")
    TokenService.grant(user, tokens=1000, reason=TokenLedger.Reason.SIGNUP_GRANT)
    with pytest.raises(ValueError):
        TokenService.charge(user, tokens=10, usage_basis="guessed")
    assert TokenService.balance(user) == 1000


@pytest.mark.django_db
def test_the_statement_carries_the_basis():
    user = _user("statement")
    TokenService.grant(user, tokens=1000, reason=TokenLedger.Reason.SIGNUP_GRANT)
    TokenService.charge(user, tokens=10, usage_basis="estimated")
    rows = TokenService.statement(user)
    assert [(r["delta"], r["usage_basis"]) for r in rows] == [(-10, "estimated"), (1000, "measured")]


@pytest.mark.django_db
def test_an_idempotent_replay_keeps_the_first_basis():
    user = _user("idem")
    TokenService.grant(user, tokens=1000, reason=TokenLedger.Reason.SIGNUP_GRANT)
    first = TokenService.charge(user, tokens=10, idem_key="usage:k1", usage_basis="measured")
    again = TokenService.charge(user, tokens=10, idem_key="usage:k1", usage_basis="estimated")
    assert again.pk == first.pk and again.usage_basis == "measured"
    assert TokenService.balance(user) == 990


@pytest.mark.django_db(transaction=True)
def test_the_migration_marks_past_usage_unknown_and_grants_measured_forwards_and_back():
    from django.core.management import call_command
    from django.db.migrations.executor import MigrationExecutor
    before, after = ("billing", "0006_ledger_seq"), ("billing", "0007_ledger_usage_basis")
    try:
        executor = MigrationExecutor(connection)
        executor.migrate([before])
        old_apps = MigrationExecutor(connection).loader.project_state([before]).apps
        User = old_apps.get_model(*settings.AUTH_USER_MODEL.split("."))
        Ledger = old_apps.get_model("billing", "TokenLedger")
        user = User.objects.create(email="basis-migrate@example.com", password="x")
        for seq, delta, reason in ((1, 1000, "signup_grant"), (2, -250, "usage"), (3, 500, "purchase"),
                                   (4, -100, "usage")):
            Ledger.objects.create(user_id=user.pk, delta=delta, reason=reason, balance_after=0, seq=seq)
        executor = MigrationExecutor(connection)
        executor.migrate([after])
        got = dict(TokenLedger.objects.filter(user_id=user.pk).values_list("seq", "usage_basis"))
        assert got == {1: "measured", 2: "unknown", 3: "measured", 4: "unknown"}
        executor = MigrationExecutor(connection)
        executor.migrate([before])                                   # backwards: the column goes
    finally:
        call_command("migrate", verbosity=0)

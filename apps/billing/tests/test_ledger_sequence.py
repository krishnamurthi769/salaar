"""FLAKY-01 (FLAKY_01_SPEC v0.3; SIGN-14): the token ledger has a reliable order.

Ledger ids are random UUIDs, so "latest row" used to be decided by `created_at` with a random tie-break. With rows in
the same clock tick (or after a backwards clock step) `balance()` read a stale row and `append()` stored a wrong
`balance_after`, corrupting the ledger. Every row now carries a per-user `seq`, assigned inside `append()`'s
transaction and unique per user; "latest" means the highest `seq`.
"""
import threading
import uuid
from datetime import datetime, timedelta
from datetime import timezone as dt_tz
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, OperationalError, connection, transaction

from apps.billing.models import TokenLedger
from apps.billing.services import TokenService

TICK = datetime(2026, 11, 16, 10, 0, 0, tzinfo=dt_tz.utc)


def _user(tag):
    return get_user_model().objects.create_user(email=f"ledger-{tag}@example.com", password="x")


def _chain(user):
    # Named columns only, so the helper also works while a later migration's column is not yet applied (DEF-CC-018).
    return list(TokenLedger.objects.filter(user_id=user.pk).order_by("seq").values_list("seq", "delta", "balance_after"))


def _descending_uuids():
    """UUIDs that sort in REVERSE insertion order: the case a (created_at, id) tie-break gets wrong."""
    counter = iter(range(10**6, 0, -1))
    return lambda: uuid.UUID(int=next(counter))


@pytest.mark.django_db
def test_rows_in_the_same_clock_tick_keep_their_order(monkeypatch):
    user = _user("tick")
    monkeypatch.setattr(TokenLedger._meta.get_field("id"), "default", _descending_uuids())
    with patch("django.utils.timezone.now", return_value=TICK):
        TokenService.grant(user, tokens=1000, reason=TokenLedger.Reason.SIGNUP_GRANT)
        TokenService.charge(user, tokens=250)
        TokenService.charge(user, tokens=250)
    assert _chain(user) == [(1, 1000, 1000), (2, -250, 750), (3, -250, 500)]
    assert TokenService.balance(user) == 500
    assert [r["delta"] for r in TokenService.statement(user)] == [-250, -250, 1000]


@pytest.mark.django_db
def test_a_backwards_clock_step_does_not_reorder_the_ledger():
    user = _user("clock")
    now = {"t": TICK}
    with patch("django.utils.timezone.now", side_effect=lambda: now["t"]):
        TokenService.grant(user, tokens=1000, reason=TokenLedger.Reason.SIGNUP_GRANT)
        now["t"] = TICK + timedelta(seconds=5)
        TokenService.charge(user, tokens=100)
        now["t"] = TICK - timedelta(seconds=30)         # the clock steps back: written with an EARLIER timestamp
        TokenService.charge(user, tokens=300)
    assert _chain(user)[-1] == (3, -300, 600)
    assert TokenService.balance(user) == 600
    assert TokenService.statement(user)[0]["delta"] == -300


@pytest.mark.django_db
def test_the_database_refuses_a_duplicate_seq_for_one_user():
    user = _user("dup")
    TokenService.grant(user, tokens=100, reason=TokenLedger.Reason.SIGNUP_GRANT)
    with pytest.raises(IntegrityError), transaction.atomic():
        TokenLedger.objects.create(user=user, delta=-1, reason=TokenLedger.Reason.USAGE, balance_after=99, seq=1)


@pytest.mark.django_db
def test_four_forced_collisions_leave_the_balance_untouched():
    """§8: the first try and all 3 retries collide -> LedgerContention; nothing written; then a charge succeeds."""
    from apps.billing.services import LedgerContention
    user = _user("exhaust")
    TokenService.grant(user, tokens=1000, reason=TokenLedger.Reason.SIGNUP_GRANT)
    before = (TokenLedger.objects.filter(user=user).count(), TokenService.balance(user), _chain(user)[-1][0])
    real_create = TokenLedger.objects.create
    attempts = {"n": 0}

    def colliding_create(**kwargs):
        attempts["n"] += 1
        raise IntegrityError("UNIQUE constraint failed: billing_token_ledger.user_id, billing_token_ledger.seq")

    with patch.object(TokenLedger.objects, "create", side_effect=colliding_create):
        with pytest.raises(LedgerContention, match="nothing was charged"):
            TokenService.charge(user, tokens=250)
    assert attempts["n"] == 4
    after = (TokenLedger.objects.filter(user=user).count(), TokenService.balance(user), _chain(user)[-1][0])
    assert after == before
    with patch.object(TokenLedger.objects, "create", side_effect=real_create):
        TokenService.charge(user, tokens=250)
    assert _chain(user)[-1] == (2, -250, 750)


@pytest.mark.django_db
def test_one_collision_is_retried_and_charged_once():
    user = _user("retry")
    TokenService.grant(user, tokens=1000, reason=TokenLedger.Reason.SIGNUP_GRANT)
    real_create = TokenLedger.objects.create
    calls = {"n": 0}

    def collide_once(**kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise IntegrityError("UNIQUE constraint failed: billing_token_ledger.user_id, billing_token_ledger.seq")
        return real_create(**kwargs)

    with patch.object(TokenLedger.objects, "create", side_effect=collide_once):
        TokenService.charge(user, tokens=250)
    assert _chain(user) == [(1, 1000, 1000), (2, -250, 750)]


@pytest.mark.django_db(transaction=True)
def test_simultaneous_charges_form_an_unbroken_sequence():
    """§7. 8 threads x 25 charges at one user, released together.

    On PostgreSQL (config.settings.postgres_test) this is the proof of the row lock: no harness retries are allowed.
    On SQLite, select_for_update is a no-op and the shared in-memory database refuses concurrent writers with
    'database table is locked'; that refusal is an SQLite artefact, so on SQLite only the harness retries it and
    reports how often. What it proves there: the sequence invariant and the IntegrityError retry path, not the lock.
    """
    on_sqlite = connection.vendor == "sqlite"
    user = _user("concurrent")
    TokenService.grant(user, tokens=10_000, reason=TokenLedger.Reason.SIGNUP_GRANT)
    threads_n, per_thread = 8, 25
    barrier = threading.Barrier(threads_n)
    errors, harness_retries = [], {"n": 0}
    lock = threading.Lock()

    def worker():
        from django.db import connection as thread_connection
        try:
            barrier.wait()
            for _ in range(per_thread):
                while True:
                    try:
                        TokenService.charge(user, tokens=1)
                        break
                    except OperationalError as exc:
                        if on_sqlite and "locked" in str(exc):
                            with lock:
                                harness_retries["n"] += 1
                            continue
                        raise
        except Exception as exc:  # noqa: BLE001 - reported to the main thread
            errors.append(repr(exc))
        finally:
            thread_connection.close()

    workers = [threading.Thread(target=worker) for _ in range(threads_n)]
    for w in workers:
        w.start()
    for w in workers:
        w.join(timeout=120)
    assert not errors, errors[:3]
    chain = _chain(user)
    charges = threads_n * per_thread
    assert [seq for seq, _, _ in chain] == list(range(1, charges + 2))        # no gaps, no duplicates
    for (_, _, previous), (_, delta, after) in zip(chain, chain[1:]):
        assert after == previous + delta                                    # unbroken balance chain
    assert TokenService.balance(user) == 10_000 - charges
    assert len(chain) == charges + 1
    if not on_sqlite:
        assert harness_retries["n"] == 0
    print(f"vendor={connection.vendor} harness_retries={harness_retries['n']} (SQLite table locks only)")


# ---- the migration's backfill (spec §2) ------------------------------------------------------------------------------

def _row(rid, created, delta, after):
    from types import SimpleNamespace
    return SimpleNamespace(id=rid, created_at=created, delta=delta, balance_after=after)


def test_backfill_orders_tied_rows_by_the_balance_chain():
    import importlib
    order_rows = importlib.import_module("apps.billing.migrations.0006_ledger_seq").order_rows
    rows = [_row("ff", TICK, -250, 500), _row("00", TICK, 1000, 1000), _row("aa", TICK, -250, 750)]
    ordered, reconciled = order_rows(rows)
    assert [(r.delta, r.balance_after) for r in ordered] == [(1000, 1000), (-250, 750), (-250, 500)]
    assert reconciled


def test_backfill_reports_a_chain_that_does_not_reconcile_and_changes_nothing():
    import importlib
    order_rows = importlib.import_module("apps.billing.migrations.0006_ledger_seq").order_rows
    rows = [_row("a", TICK, 1000, 1000), _row("b", TICK, -250, 750), _row("c", TICK, -250, 750)]
    ordered, reconciled = order_rows(rows)
    assert not reconciled
    assert sorted((r.delta, r.balance_after) for r in ordered) == sorted((r.delta, r.balance_after) for r in rows)


@pytest.mark.django_db(transaction=True)
def test_the_migration_backfills_existing_rows_forwards_and_back():
    """Forwards and backwards on SQLite. PostgreSQL waits for deployment step 6 (recorded as unverified until then)."""
    from django.core.management import call_command
    from django.db.migrations.executor import MigrationExecutor
    try:
        executor = MigrationExecutor(connection)
        executor.migrate([("billing", "0005_token_ledger_idempotency")])
        old_apps = MigrationExecutor(connection).loader.project_state(
            [("billing", "0005_token_ledger_idempotency")]).apps
        User = old_apps.get_model(*settings.AUTH_USER_MODEL.split("."))
        Ledger = old_apps.get_model("billing", "TokenLedger")
        user = User.objects.create(email="ledger-migrate@example.com", password="x")
        for rid, delta, after in ((3, -250, 500), (1, 1000, 1000), (2, -250, 750)):
            Ledger.objects.create(id=uuid.UUID(int=10**6 - rid), user_id=user.pk, delta=delta,
                                  reason="usage", balance_after=after, created_at=TICK)
        Ledger.objects.filter(user_id=user.pk).update(created_at=TICK)        # auto_now_add overrides on create
        executor = MigrationExecutor(connection)
        executor.migrate([("billing", "0006_ledger_seq")])
        assert _chain(user) == [(1, 1000, 1000), (2, -250, 750), (3, -250, 500)]
        executor = MigrationExecutor(connection)
        executor.migrate([("billing", "0005_token_ledger_idempotency")])           # backwards: the column goes
    finally:
        call_command("migrate", verbosity=0)

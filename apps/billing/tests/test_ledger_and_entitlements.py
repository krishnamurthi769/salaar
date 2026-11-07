import pytest

from apps.billing.models import Plan, Subscription, TokenLedger
from apps.billing.services import (
    TokenService,
    activate_subscription,
    resolve_entitlements,
    upgrade_options,
)


@pytest.fixture
def plans(db):
    """The catalogue seeded by migration 0003 — tests must not recreate it."""
    return Plan.objects.get(code="free"), Plan.objects.get(code="pro")


@pytest.mark.django_db
def test_the_ledger_is_append_only_and_the_balance_is_a_running_total(fresh_user):
    TokenService.grant(fresh_user, tokens=1000, reason="signup_grant")
    TokenService.charge(fresh_user, tokens=250)
    TokenService.charge(fresh_user, tokens=250)
    assert TokenService.balance(fresh_user) == 500
    assert TokenLedger.objects.filter(user=fresh_user).count() == 3
    # The stored balance matches the sum of the deltas.
    assert sum(TokenLedger.objects.filter(user=fresh_user).values_list("delta", flat=True)) == 500


@pytest.mark.django_db
def test_a_zero_charge_is_a_no_op_and_never_a_credit(fresh_user):
    TokenService.grant(fresh_user, tokens=100, reason="signup_grant")
    assert TokenService.charge(fresh_user, tokens=0) is None
    assert TokenService.charge(fresh_user, tokens=-50) is None
    assert TokenService.balance(fresh_user) == 100


@pytest.mark.django_db
def test_the_signup_grant_is_granted_exactly_once(fresh_user):
    assert TokenService.ensure_signup_grant(fresh_user) is not None
    assert TokenService.ensure_signup_grant(fresh_user) is None
    assert TokenLedger.objects.filter(user=fresh_user, reason="signup_grant").count() == 1


@pytest.mark.django_db
def test_entitlements_fall_back_to_the_free_plan(user, plans):
    free, _pro = plans
    entitlements = resolve_entitlements(user)
    assert entitlements.plan_code == "free"
    assert entitlements.subscription_status is None


@pytest.mark.django_db
def test_activating_a_subscription_changes_entitlements(user, plans):
    free, pro = plans
    activate_subscription(user, pro)
    entitlements = resolve_entitlements(user)
    assert entitlements.plan_code == "pro"
    assert entitlements.token_quota == 500_000
    assert entitlements.subscription_status == "active"


@pytest.mark.django_db
def test_upgrading_closes_the_previous_live_subscription(user, plans):
    free, pro = plans
    activate_subscription(user, free)
    activate_subscription(user, pro)
    live = Subscription.objects.filter(user=user, status="active")
    assert live.count() == 1
    assert live.first().plan == pro
    assert Subscription.objects.filter(user=user, status="canceled").count() == 1


@pytest.mark.django_db
def test_upgrade_options_exclude_the_current_plan(user, plans):
    free, _pro = plans
    activate_subscription(user, free)
    codes = [option["plan_code"] for option in upgrade_options("free")]
    assert "pro" in codes and "free" not in codes

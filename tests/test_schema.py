"""Guard-rails that protect the money and ordering rules from accidental regression."""
import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.agents.models import AgentRun
from apps.billing.models import Plan, Subscription, TokenLedger
from apps.conversations.models import Conversation, Message


@pytest.mark.django_db
def test_only_one_live_subscription_per_user(user):
    plan = Plan.objects.get(code="pro")
    Subscription.objects.create(
        user=user, plan=plan, status="active",
        period_end=timezone.now() + timezone.timedelta(days=30),
    )
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Subscription.objects.create(
                user=user, plan=plan, status="active",
                period_end=timezone.now() + timezone.timedelta(days=30),
            )


@pytest.mark.django_db
def test_message_seq_is_unique_within_a_conversation(user):
    conversation = Conversation.objects.create(user=user, title="T")
    Message.objects.create(conversation=conversation, role="user", content="hi", seq=1)
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Message.objects.create(conversation=conversation, role="assistant", content="yo", seq=1)


@pytest.mark.django_db
def test_token_ledger_records_a_running_balance(user):
    # FLAKY-01 (SIGN-14): every ledger row carries its per-user seq; TokenService.append() assigns it in the app.
    TokenLedger.objects.create(user=user, delta=5000, reason="signup_grant", balance_after=5000, seq=1)
    TokenLedger.objects.create(user=user, delta=-1200, reason="usage", balance_after=3800, seq=2)
    assert sum(TokenLedger.objects.filter(user=user).values_list("delta", flat=True)) == 3800


@pytest.mark.django_db
def test_agent_run_exposes_a_terminal_status(user):
    conversation = Conversation.objects.create(user=user, title="T")
    message = Message.objects.create(conversation=conversation, role="user", content="hi", seq=1)
    run = AgentRun.objects.create(message=message, status="running")
    assert run.is_terminal is False
    run.status = "done"
    run.save(update_fields=["status"])
    assert run.is_terminal is True

"""Checkout: turn a plan choice into a gateway order, exactly once."""
from __future__ import annotations

import logging

from django.db import IntegrityError, transaction

from apps.billing.gateway import PaymentGatewayError, get_gateway
from apps.billing.models import Payment, Plan
from apps.billing.services import audit

logger = logging.getLogger("salaar.billing")


class CheckoutError(Exception):
    pass


def create_checkout(*, user, plan: Plan, idempotency_key: str, correlation_id: str = "") -> Payment:
    """Create (or return) the payment for this idempotency key.

    A repeat call with the same key returns the original record and does **not**
    create a second gateway order — that is what makes a retried checkout safe.
    """
    if not idempotency_key:
        raise CheckoutError("An idempotency key is required.")

    existing = Payment.objects.filter(idem_key=idempotency_key).first()
    if existing:
        if existing.user_id != user.id:
            raise CheckoutError("That idempotency key belongs to another account.")
        logger.info("checkout replayed", extra={"event": "checkout_replay"})
        return existing

    if plan.price_inr <= 0:
        raise CheckoutError("That plan does not require payment.")

    try:
        with transaction.atomic():
            payment = Payment.objects.create(
                user=user, plan=plan, gateway=get_gateway().name,
                amount=plan.price_inr, currency="INR",
                status=Payment.Status.CREATED, idem_key=idempotency_key[:128],
            )
    except IntegrityError:
        # Lost a race with a concurrent identical request: return the winner.
        return Payment.objects.get(idem_key=idempotency_key)

    try:
        order = get_gateway().create_order(
            amount_paise=plan.amount_paise, currency="INR",
            receipt=str(payment.id),
            notes={"plan": plan.code, "user_id": str(user.id)},
        )
    except PaymentGatewayError:
        payment.status = Payment.Status.FAILED
        payment.save(update_fields=["status", "updated_at"])
        audit(actor=user, action="checkout_failed", target=str(payment.id),
              data={"plan": plan.code}, correlation_id=correlation_id)
        raise

    payment.gateway_order_id = order.get("id", "")
    payment.save(update_fields=["gateway_order_id", "updated_at"])
    audit(actor=user, action="checkout_created", target=str(payment.id),
          data={"plan": plan.code, "amount": str(payment.amount)},
          correlation_id=correlation_id)
    logger.info("checkout created", extra={"event": "checkout_created", "plan": plan.code})
    return payment

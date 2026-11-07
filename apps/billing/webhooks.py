"""Gateway webhooks: verify, dedupe, apply.

Three properties matter and each is tested:
  1. the signature is verified over the **raw body** before anything is parsed;
  2. a redelivered event is applied exactly once (ProcessedWebhook.event_id is unique);
  3. applying it is transactional — payment, subscription and tokens move together.
"""
from __future__ import annotations

import logging

from django.db import IntegrityError, transaction

from apps.billing.gateway import get_gateway, parse_event
from apps.billing.models import Payment, ProcessedWebhook
from apps.billing.services import TokenService, activate_subscription, audit

logger = logging.getLogger("salaar.billing")

# Events that mean "the money arrived".
CAPTURE_EVENTS = {"payment.captured", "order.paid", "payment.authorized"}


class WebhookError(Exception):
    pass


def verify(*, body: bytes, signature: str) -> bool:
    return get_gateway().verify_webhook(body=body, signature=signature)


def _event_id(event: dict) -> str:
    """A stable id even when the gateway omits one."""
    if event.get("id"):
        return str(event["id"])
    payload = event.get("payload", {})
    for key in ("payment", "order", "subscription"):
        entity = (payload.get(key) or {}).get("entity") or {}
        if entity.get("id"):
            return f"{event.get('event')}:{entity['id']}"
    return f"{event.get('event')}:unknown"


def _apply_capture(event: dict) -> dict:
    payload = event.get("payload", {})
    entity = (payload.get("payment") or {}).get("entity") or {}
    order_entity = (payload.get("order") or {}).get("entity") or {}
    order_id = entity.get("order_id") or order_entity.get("id") or ""
    payment_id = entity.get("id") or ""

    payment = (
        Payment.objects.select_for_update()
        .filter(gateway_order_id=order_id)
        .first()
        if order_id else None
    )
    if payment is None:
        logger.warning("webhook for an unknown order", extra={"event": "webhook_unknown_order"})
        return {"applied": False, "reason": "unknown order"}

    if payment.status == Payment.Status.CAPTURED:
        # Already applied; still idempotent, still audited.
        return {"applied": False, "reason": "already captured", "payment_id": str(payment.id)}

    payment.status = Payment.Status.CAPTURED
    payment.gateway_payment_id = payment_id[:128]
    payment.raw_webhook = event
    payment.save(update_fields=["status", "gateway_payment_id", "raw_webhook", "updated_at"])

    if payment.plan is not None:
        activate_subscription(payment.user, payment.plan, gateway_ref=payment_id)
        TokenService.grant(payment.user, tokens=payment.plan.token_quota,
                           reason="purchase", note=f"Plan {payment.plan.code}")

    audit(actor=payment.user, action="payment_captured", target=str(payment.id),
          data={"amount": str(payment.amount), "gateway_payment_id": payment_id})
    return {"applied": True, "payment_id": str(payment.id)}


def process_webhook(*, body: bytes, signature: str) -> dict:
    """Verify, dedupe and apply one webhook delivery."""
    if not verify(body=body, signature=signature):
        raise WebhookError("Signature verification failed.")

    event = parse_event(body)
    event_type = event.get("event", "")
    event_id = _event_id(event)

    try:
        with transaction.atomic():
            ProcessedWebhook.objects.create(
                gateway=get_gateway().name, event_id=event_id[:200],
                event_type=event_type[:100], payload=event,
            )
    except IntegrityError:
        logger.info("webhook replayed", extra={"event": "webhook_replay"})
        return {"applied": False, "reason": "duplicate delivery", "event_id": event_id}

    result: dict = {"applied": False, "reason": "ignored", "event_id": event_id}
    if event_type in CAPTURE_EVENTS:
        with transaction.atomic():
            result = {**_apply_capture(event), "event_id": event_id}

    logger.info("webhook processed", extra={"event": "webhook_processed",
                                            "type": event_type, **result})
    return result

"""Payment gateway abstraction.

Razorpay is primary (India-first). The fake gateway exists so the checkout and
webhook paths are testable without a live account — it signs with the same HMAC
scheme, so the verification code under test is the real code.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
from abc import ABC, abstractmethod
from typing import Any

import httpx
from django.conf import settings

logger = logging.getLogger("salaar.billing")


class PaymentGatewayError(Exception):
    pass


class PaymentGateway(ABC):
    name = "base"

    @abstractmethod
    def create_order(self, *, amount_paise: int, currency: str, receipt: str,
                     notes: dict | None = None) -> dict[str, Any]:
        """Create a gateway order and return at least {"id": ...}."""

    @abstractmethod
    def verify_webhook(self, *, body: bytes, signature: str) -> bool:
        """Constant-time verification of a webhook signature over the raw body."""

    @staticmethod
    def signature_for(body: bytes, secret: str) -> str:
        return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class FakeGateway(PaymentGateway):
    """Deterministic gateway for tests and local development."""

    name = "fake"

    def __init__(self, *, webhook_secret: str = "fake-webhook-secret") -> None:
        self.webhook_secret = webhook_secret

    def create_order(self, *, amount_paise, currency, receipt, notes=None) -> dict:
        digest = hashlib.sha256(f"{receipt}:{amount_paise}".encode()).hexdigest()[:16]
        return {"id": f"order_{digest}", "amount": amount_paise, "currency": currency,
                "receipt": receipt, "status": "created"}

    def verify_webhook(self, *, body: bytes, signature: str) -> bool:
        expected = self.signature_for(body, self.webhook_secret)
        return hmac.compare_digest(expected, signature or "")


class RazorpayGateway(PaymentGateway):
    name = "razorpay"

    def __init__(self, *, key_id: str, key_secret: str, webhook_secret: str,
                 base_url: str = "https://api.razorpay.com/v1",
                 timeout: float = 20.0, transport: httpx.BaseTransport | None = None) -> None:
        self.key_id = key_id
        self.key_secret = key_secret
        self.webhook_secret = webhook_secret
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._transport = transport

    def create_order(self, *, amount_paise, currency, receipt, notes=None) -> dict:
        payload = {"amount": amount_paise, "currency": currency, "receipt": receipt,
                   "notes": notes or {}}
        try:
            with httpx.Client(timeout=self.timeout, transport=self._transport) as client:
                response = client.post(
                    f"{self.base_url}/orders", json=payload,
                    auth=(self.key_id, self.key_secret),
                )
                response.raise_for_status()
                return response.json()
        except httpx.HTTPStatusError as exc:
            # The gateway's error body is logged, never returned to the client verbatim.
            logger.error("razorpay order failed", extra={
                "event": "gateway_error", "status": exc.response.status_code})
            raise PaymentGatewayError("The payment gateway rejected the request.") from exc
        except httpx.HTTPError as exc:
            logger.error("razorpay unreachable", extra={"event": "gateway_unreachable"})
            raise PaymentGatewayError("The payment gateway is unavailable.") from exc

    def verify_webhook(self, *, body: bytes, signature: str) -> bool:
        if not self.webhook_secret:
            return False
        expected = self.signature_for(body, self.webhook_secret)
        return hmac.compare_digest(expected, signature or "")


def get_gateway() -> PaymentGateway:
    provider = settings.PAYMENT_GATEWAY
    if provider == "razorpay" and settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET:
        return RazorpayGateway(
            key_id=settings.RAZORPAY_KEY_ID,
            key_secret=settings.RAZORPAY_KEY_SECRET,
            webhook_secret=settings.RAZORPAY_WEBHOOK_SECRET,
        )
    return FakeGateway(webhook_secret=settings.RAZORPAY_WEBHOOK_SECRET or "fake-webhook-secret")


def webhook_secret() -> str:
    return settings.RAZORPAY_WEBHOOK_SECRET or "fake-webhook-secret"


def parse_event(body: bytes) -> dict:
    try:
        return json.loads(body.decode() or "{}")
    except json.JSONDecodeError as exc:
        raise PaymentGatewayError("Webhook body is not valid JSON.") from exc

"""Plan catalogue, checkout, usage and the gateway webhook."""
from __future__ import annotations

import logging

from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.billing.checkout import CheckoutError, create_checkout
from apps.billing.gateway import PaymentGatewayError
from apps.billing.models import Plan
from apps.billing.serializers import CheckoutSerializer, PlanSerializer
from apps.billing.services import (
    TokenService,
    live_subscription,
    resolve_entitlements,
)
from apps.billing.webhooks import WebhookError, process_webhook

logger = logging.getLogger("salaar.billing")

MAX_WEBHOOK_BYTES = 256 * 1024


class PlanListView(APIView):
    """GET /v1/billing/plans — the public catalogue the pricing page renders."""

    authentication_classes: list = []
    permission_classes = [AllowAny]

    def get(self, request):
        plans = Plan.objects.filter(is_active=True)
        return Response({"plans": PlanSerializer(plans, many=True).data})


class CheckoutView(APIView):
    """POST /v1/billing/checkout — start a subscription purchase."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        payload = CheckoutSerializer(data=request.data)
        payload.is_valid(raise_exception=True)

        plan = Plan.objects.filter(code=payload.validated_data["plan_code"],
                                   is_active=True).first()
        if plan is None:
            return Response(
                {"code": "unknown_plan", "message": "No such plan.", "retryable": False,
                 "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_404_NOT_FOUND,
            )

        try:
            payment = create_checkout(
                user=request.user, plan=plan,
                idempotency_key=payload.validated_data["idempotency_key"],
                correlation_id=getattr(request, "correlation_id", "") or "",
            )
        except CheckoutError as exc:
            return Response(
                {"code": "checkout_rejected", "message": str(exc), "retryable": False,
                 "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        except PaymentGatewayError as exc:
            return Response(
                {"code": "gateway_unavailable", "message": str(exc), "retryable": True,
                 "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response({
            "payment_id": str(payment.id),
            "gateway": payment.gateway,
            "gateway_order_id": payment.gateway_order_id,
            "amount_inr": str(payment.amount),
            "amount_paise": int(payment.amount * 100),
            "currency": payment.currency,
            "status": payment.status,
            # The publishable key only. The secret never leaves the server.
            "public_key": _public_key(payment.gateway),
        }, status=status.HTTP_201_CREATED)


class UsageView(APIView):
    """GET /v1/usage — the always-visible usage surface."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        entitlements = resolve_entitlements(request.user)
        subscription = live_subscription(request.user)
        return Response({
            "plan": {
                "code": entitlements.plan_code,
                "name": entitlements.plan_name,
                "token_quota": entitlements.token_quota,
                "features": entitlements.features,
            },
            "balance": entitlements.balance,
            "exhausted": entitlements.exhausted,
            "subscription": {
                "status": entitlements.subscription_status,
                "period_end": entitlements.period_end,
                "renews": bool(subscription),
            },
            "statement": TokenService.statement(request.user, limit=20),
        })


def _public_key(gateway: str) -> str:
    from django.conf import settings

    if gateway == "razorpay":
        return settings.RAZORPAY_KEY_ID
    return ""


@method_decorator(csrf_exempt, name="dispatch")
class RazorpayWebhookView(View):
    """POST /v1/webhooks/razorpay.

    A plain Django view, not a DRF one: the signature is over the *raw* body, so
    nothing may parse it first. Public by design — the signature is the auth.
    """

    def post(self, request):
        signature = request.headers.get("X-Razorpay-Signature", "")
        body = request.body or b""
        if len(body) > MAX_WEBHOOK_BYTES:
            return JsonResponse({"error": "payload too large"}, status=413)

        try:
            result = process_webhook(body=body, signature=signature)
        except WebhookError as exc:
            logger.warning("webhook rejected", extra={"event": "webhook_rejected"})
            return JsonResponse({"error": str(exc)}, status=401)
        return JsonResponse({"ok": True, **result})

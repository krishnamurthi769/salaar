"""The Phase 5 exit criterion: payments are idempotent and audited."""
import json

import pytest
from django.test import override_settings
from django.urls import reverse

from apps.billing.gateway import FakeGateway
from apps.billing.models import Payment, Plan, ProcessedWebhook, Subscription, TokenLedger
from apps.billing.services import TokenService
from apps.ops.models import AuditLog

PASSWORD = "correct-horse-battery-staple-42"
SECRET = "test-webhook-secret"


@pytest.fixture
def pro_plan(db):
    """The Pro plan from the seeded catalogue."""
    return Plan.objects.get(code="pro")


@pytest.fixture
def authed(api_client, db):
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.create_user(email="pay@example.com", password=PASSWORD)
    token = api_client.post("/v1/auth/login",
                            {"email": user.email, "password": PASSWORD}, format="json").json()["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return api_client, user


def _webhook_body(order_id: str, payment_id: str = "pay_123", event_id: str = "evt_1") -> bytes:
    return json.dumps({
        "id": event_id,
        "event": "payment.captured",
        "payload": {"payment": {"entity": {"id": payment_id, "order_id": order_id}},
                    "order": {"entity": {"id": order_id}}},
    }).encode()


def _sign(body: bytes) -> str:
    return FakeGateway.signature_for(body, SECRET)


@override_settings(PAYMENT_GATEWAY="razorpay", RAZORPAY_WEBHOOK_SECRET=SECRET)
@pytest.mark.django_db
def test_checkout_creates_a_payment_and_a_gateway_order(authed, pro_plan):
    client, user = authed
    response = client.post(reverse("billing-checkout"),
                           {"plan_code": "pro", "idempotency_key": "key-1"}, format="json")
    assert response.status_code == 201
    body = response.json()
    assert body["amount_inr"] == "999.00"
    assert body["amount_paise"] == 99900
    assert body["gateway_order_id"].startswith("order_")
    payment = Payment.objects.get(idem_key="key-1")
    assert payment.user == user and payment.status == "created"


@override_settings(PAYMENT_GATEWAY="razorpay", RAZORPAY_WEBHOOK_SECRET=SECRET)
@pytest.mark.django_db
def test_replaying_a_checkout_does_not_create_a_second_payment(authed, pro_plan):
    client, _ = authed
    first = client.post(reverse("billing-checkout"),
                        {"plan_code": "pro", "idempotency_key": "same"}, format="json").json()
    second = client.post(reverse("billing-checkout"),
                         {"plan_code": "pro", "idempotency_key": "same"}, format="json").json()
    assert first["payment_id"] == second["payment_id"]
    assert first["gateway_order_id"] == second["gateway_order_id"]
    assert Payment.objects.filter(idem_key="same").count() == 1


@override_settings(PAYMENT_GATEWAY="razorpay", RAZORPAY_WEBHOOK_SECRET=SECRET)
@pytest.mark.django_db
def test_a_webhook_with_a_bad_signature_is_rejected(authed, pro_plan):
    client, _ = authed
    client.post(reverse("billing-checkout"),
                {"plan_code": "pro", "idempotency_key": "k"}, format="json")
    body = _webhook_body("order_whatever")
    response = client.post(reverse("razorpay-webhook"), data=body,
                           content_type="application/json",
                           HTTP_X_RAZORPAY_SIGNATURE="not-a-signature")
    assert response.status_code == 401
    assert Payment.objects.get(idem_key="k").status == "created"


@override_settings(PAYMENT_GATEWAY="razorpay", RAZORPAY_WEBHOOK_SECRET=SECRET)
@pytest.mark.django_db
def test_a_captured_payment_activates_the_subscription_and_grants_tokens(authed, pro_plan):
    client, user = authed
    checkout = client.post(reverse("billing-checkout"),
                           {"plan_code": "pro", "idempotency_key": "k2"}, format="json").json()
    body = _webhook_body(checkout["gateway_order_id"])

    response = client.post(reverse("razorpay-webhook"), data=body,
                           content_type="application/json",
                           HTTP_X_RAZORPAY_SIGNATURE=_sign(body))
    assert response.status_code == 200 and response.json()["applied"] is True

    assert Payment.objects.get(idem_key="k2").status == "captured"
    subscription = Subscription.objects.get(user=user, status="active")
    assert subscription.plan == pro_plan
    assert TokenService.balance(user) == 500_000
    assert AuditLog.objects.filter(action="payment_captured").count() == 1
    assert AuditLog.objects.filter(action="subscription_activated").count() == 1
    assert AuditLog.objects.filter(action="tokens_granted").count() == 1


@override_settings(PAYMENT_GATEWAY="razorpay", RAZORPAY_WEBHOOK_SECRET=SECRET)
@pytest.mark.django_db
def test_a_redelivered_webhook_is_applied_exactly_once(authed, pro_plan):
    client, user = authed
    checkout = client.post(reverse("billing-checkout"),
                           {"plan_code": "pro", "idempotency_key": "k3"}, format="json").json()
    body = _webhook_body(checkout["gateway_order_id"], event_id="evt_same")

    first = client.post(reverse("razorpay-webhook"), data=body, content_type="application/json",
                        HTTP_X_RAZORPAY_SIGNATURE=_sign(body)).json()
    second = client.post(reverse("razorpay-webhook"), data=body, content_type="application/json",
                         HTTP_X_RAZORPAY_SIGNATURE=_sign(body)).json()

    assert first["applied"] is True
    assert second["applied"] is False and second["reason"] == "duplicate delivery"
    assert ProcessedWebhook.objects.filter(event_id="evt_same").count() == 1
    # The user was credited once, not twice.
    assert TokenService.balance(user) == 500_000
    assert TokenLedger.objects.filter(user=user, reason="purchase").count() == 1
    assert Subscription.objects.filter(user=user, status="active").count() == 1


@override_settings(PAYMENT_GATEWAY="razorpay", RAZORPAY_WEBHOOK_SECRET=SECRET)
@pytest.mark.django_db
def test_a_webhook_for_an_unknown_order_changes_nothing(authed, pro_plan):
    client, user = authed
    body = _webhook_body("order_does_not_exist", event_id="evt_unknown")
    response = client.post(reverse("razorpay-webhook"), data=body,
                           content_type="application/json",
                           HTTP_X_RAZORPAY_SIGNATURE=_sign(body))
    assert response.status_code == 200
    assert response.json()["applied"] is False
    assert Subscription.objects.filter(user=user).count() == 0
    assert TokenService.balance(user) == 0


@override_settings(PAYMENT_GATEWAY="razorpay", RAZORPAY_WEBHOOK_SECRET=SECRET)
@pytest.mark.django_db
def test_a_checkout_for_a_free_plan_is_rejected(authed, db):
    client, _ = authed
    response = client.post(reverse("billing-checkout"),
                           {"plan_code": "free", "idempotency_key": "k4"}, format="json")
    assert response.status_code == 400
    assert response.json()["code"] == "checkout_rejected"


@pytest.mark.django_db
def test_the_plan_catalogue_is_public(api_client, pro_plan):
    response = api_client.get(reverse("billing-plans"))
    assert response.status_code == 200
    codes = [p["code"] for p in response.json()["plans"]]
    assert "pro" in codes and "free" in codes

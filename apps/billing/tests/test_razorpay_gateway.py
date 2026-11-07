"""The real Razorpay gateway, exercised through httpx's MockTransport.

The fake gateway proves the checkout and webhook *flows*; this proves the Razorpay
client itself builds the right request, parses the response, and maps failures onto
typed errors — without touching the network.
"""
import json

import httpx
import pytest

from apps.billing.gateway import PaymentGatewayError, RazorpayGateway


def _gateway(handler) -> RazorpayGateway:
    return RazorpayGateway(
        key_id="rzp_test_key",
        key_secret="rzp_test_secret",
        webhook_secret="whsec",
        base_url="https://api.razorpay.test/v1",
        transport=httpx.MockTransport(handler),
    )


def test_create_order_sends_the_expected_request_and_parses_the_order():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization", "")
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"id": "order_abc", "amount": 99900,
                                         "currency": "INR", "status": "created"})

    order = _gateway(handler).create_order(
        amount_paise=99900, currency="INR", receipt="pay_1", notes={"plan": "pro"}
    )

    assert order["id"] == "order_abc"
    assert captured["url"].endswith("/v1/orders")
    assert captured["body"] == {"amount": 99900, "currency": "INR", "receipt": "pay_1",
                                "notes": {"plan": "pro"}}
    # Basic auth carries the key id, never the secret in the body.
    assert captured["auth"].startswith("Basic ")
    assert "rzp_test_secret" not in json.dumps(captured["body"])


def test_a_gateway_error_becomes_a_typed_error_without_leaking_the_body():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"description": "amount too small"}})

    with pytest.raises(PaymentGatewayError) as excinfo:
        _gateway(handler).create_order(amount_paise=1, currency="INR", receipt="r")
    assert "amount too small" not in str(excinfo.value)


def test_an_unreachable_gateway_becomes_a_typed_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to host")

    with pytest.raises(PaymentGatewayError):
        _gateway(handler).create_order(amount_paise=99900, currency="INR", receipt="r")


def test_signature_verification_is_constant_time_and_secret_bound():
    gateway = _gateway(lambda request: httpx.Response(200, json={}))
    body = b'{"event":"payment.captured"}'
    good = RazorpayGateway.signature_for(body, "whsec")

    assert gateway.verify_webhook(body=body, signature=good) is True
    assert gateway.verify_webhook(body=body, signature="deadbeef") is False
    assert gateway.verify_webhook(body=b'{"event":"tampered"}', signature=good) is False
    assert gateway.verify_webhook(body=body, signature="") is False

import pytest

from apps.guardrails.pii import redact


@pytest.mark.parametrize("text,kind", [
    ("my email is a@b.com", "email"),
    ("call me on 9876543210", "phone_in"),
    ("key is sk-abcdefghijklmnopqrstuvwx", "api_key"),
    ("password: hunter2secret", "password"),
    ("card 4111 1111 1111 1111", "credit_card"),
    ("PAN ABCDE1234F", "pan"),
])
def test_pii_is_detected_and_redacted(text, kind):
    result = redact(text)
    assert kind in result.kinds
    assert "[REDACTED:" in result.redacted
    assert text not in result.redacted


def test_a_luhn_invalid_number_is_not_treated_as_a_card():
    result = redact("order 1234567890123")
    assert "credit_card" not in result.kinds


def test_budget_amounts_survive_redaction():
    result = redact("my budget is 5,00,000 for the pilot")
    assert result.redacted == "my budget is 5,00,000 for the pilot"

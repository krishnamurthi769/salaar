import pytest

from apps.llm.breaker import CircuitBreaker
from apps.llm.budget import Budget
from apps.llm.errors import BudgetExceeded, ProviderTimeout
from apps.llm.retry import call_with_retries
from apps.llm.types import Usage


def test_retry_succeeds_after_transient_failures():
    attempts = {"n": 0}

    def flaky():
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise ProviderTimeout("boom")
        return "ok"

    slept = []
    assert call_with_retries(flaky, attempts=5, sleep=slept.append) == "ok"
    assert len(slept) == 2  # two backoff sleeps between three attempts


def test_retry_does_not_retry_non_retryable_errors():
    from apps.llm.errors import ProviderBadRequest

    def bad():
        raise ProviderBadRequest("nope")

    with pytest.raises(ProviderBadRequest):
        call_with_retries(bad, attempts=5, sleep=lambda _: None)


def test_circuit_breaker_opens_then_half_opens_after_the_cooldown():
    now = {"t": 1000.0}
    breaker = CircuitBreaker(threshold=2, reset_after=30, clock=lambda: now["t"])
    assert breaker.allow("p")
    breaker.record_failure("p")
    assert breaker.allow("p")
    breaker.record_failure("p")
    assert breaker.state("p") == "open"
    assert not breaker.allow("p")
    now["t"] += 31
    assert breaker.state("p") == "half_open"
    assert breaker.allow("p")
    breaker.record_success("p")
    assert breaker.state("p") == "closed"


def test_budget_charges_and_then_refuses():
    budget = Budget(max_tokens=100)
    budget.charge(Usage(input_tokens=40, output_tokens=10))
    assert budget.used_tokens == 50 and budget.remaining == 50
    with pytest.raises(BudgetExceeded):
        budget.charge(Usage(input_tokens=40, output_tokens=40))

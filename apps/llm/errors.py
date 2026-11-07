"""Provider and budget errors.

These subclass DomainError so the API boundary renders them in the house shape
{code, message, retryable, trace_id} without any special-casing.
"""
from apps.core.errors import DomainError


class LLMError(DomainError):
    code = "llm_error"
    message = "The model could not complete this request."


class ProviderTimeout(LLMError):
    code = "provider_timeout"
    retryable = True
    message = "The model provider timed out."


class ProviderUnavailable(LLMError):
    code = "provider_unavailable"
    retryable = True
    message = "The model provider is temporarily unavailable."


class ProviderAuthError(LLMError):
    code = "provider_auth"
    message = "The model provider rejected our credentials."


class ProviderBadRequest(LLMError):
    code = "provider_bad_request"
    message = "The model provider rejected the request."


class ProviderBadResponse(LLMError):
    """A 200 whose body we cannot parse. Usually a proxy or a wrong base URL."""

    code = "provider_bad_response"
    retryable = True
    message = "The model provider returned a response we could not read."


class CircuitOpen(LLMError):
    code = "circuit_open"
    retryable = True
    message = "The model provider is being rested after repeated failures."


class BudgetExceeded(LLMError):
    code = "budget_exceeded"
    message = "This request would exceed its token budget."


class SchemaValidationError(LLMError):
    code = "schema_invalid"
    message = "The model returned a response that did not match the required schema."

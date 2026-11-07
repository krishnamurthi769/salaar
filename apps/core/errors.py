"""One error shape for the whole API: {code, message, retryable, trace_id}."""
from typing import Any

from django.db import DatabaseError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from apps.core.context import correlation_id_var


class DomainError(Exception):
    """Base class for expected, client-visible errors raised by application code.

    Anything that is not a DomainError is treated as an internal error and is not
    leaked to the client.
    """

    code = "domain_error"
    http_status = status.HTTP_400_BAD_REQUEST
    retryable = False
    message = "Something about this request could not be processed."

    def __init__(self, message: str | None = None, *, code: str | None = None,
                 http_status: int | None = None, retryable: bool | None = None):
        if message:
            self.message = message
        if code:
            self.code = code
        if http_status:
            self.http_status = http_status
        if retryable is not None:
            self.retryable = retryable
        super().__init__(self.message)


class OutOfScopeError(DomainError):
    """Raised by the guardrail layer (Phase 2) when a request is outside the domain."""

    code = "out_of_scope"
    http_status = status.HTTP_200_OK  # a refusal is a valid answer, not a failure
    message = "That request is outside what SALAAR can help with."


class BudgetExceededError(DomainError):
    """Raised when a user or task exceeds its token budget."""

    code = "budget_exceeded"
    http_status = status.HTTP_402_PAYMENT_REQUIRED
    message = "You have run out of tokens for your current plan."


class SecurityConfigurationError(DomainError):
    """Raised when a request or configuration attempts to bypass mandatory security boundaries."""

    code = "security_bypass_prohibited"
    http_status = status.HTTP_403_FORBIDDEN
    retryable = False
    message = "Bypassing the mandatory server-side financial release gate is strictly prohibited."


def _payload(code: str, message: str, retryable: bool, trace_id: str | None) -> dict[str, Any]:
    return {"code": code, "message": message, "retryable": retryable, "trace_id": trace_id}


def _flatten(detail: Any, field: str | None = None) -> list[str]:
    """Turn DRF's nested error structure into readable sentences.

    A validation error is a dict of field -> list of messages, and a serializer can
    nest them further. Reading only a top-level "detail" key loses the reason
    entirely — which is exactly what a user needs most.
    """
    messages: list[str] = []
    if isinstance(detail, dict):
        for key, value in detail.items():
            messages.extend(
                _flatten(value, None if key in ("detail", "non_field_errors") else key)
            )
    elif isinstance(detail, (list, tuple)):
        for item in detail:
            messages.extend(_flatten(item, field))
    elif detail not in (None, ""):
        text = str(detail).strip()
        if text:
            messages.append(f"{field}: {text}" if field else text)
    return messages


#: A database that has not been migrated answers its first query with "relation X does
#: not exist". Which table is named depends on the request, so the message is always a
#: red herring — it is a deployment state, not a fault in the request.
_UNMIGRATED_HINTS = ("does not exist", "no such table", "undefined table")


def _looks_unmigrated(exc: BaseException) -> bool:
    text = str(exc).lower()
    return isinstance(exc, DatabaseError) and any(h in text for h in _UNMIGRATED_HINTS)


def exception_handler(exc, context):
    """DRF exception handler that normalises every error into the house shape."""
    trace_id = correlation_id_var.get(None)

    if isinstance(exc, DomainError):
        return Response(
            _payload(exc.code, exc.message, exc.retryable, trace_id), status=exc.http_status
        )

    if _looks_unmigrated(exc):
        return Response(
            _payload(
                "database_not_migrated",
                "The database is missing tables, so this request could not be served. "
                "Run: python manage.py migrate --settings=config.settings.dev",
                True,
                trace_id,
            ),
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    response = drf_exception_handler(exc, context)
    if response is not None:
        messages = _flatten(response.data)
        message = " ".join(messages) or "The request could not be processed."
        retryable = response.status_code in (429, 502, 503, 504)
        response.data = _payload(
            getattr(exc, "default_code", "error"), message, retryable, trace_id
        )
        return response

    # Unhandled exception: let Django's 500 machinery log it; do not leak internals.
    return None

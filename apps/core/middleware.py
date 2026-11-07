"""Correlation-id propagation and one structured access log per request."""
import logging
import time
import uuid

from apps.core.context import correlation_id_var

logger = logging.getLogger("salaar.request")

CORRELATION_HEADER = "X-Request-ID"


class CorrelationIdMiddleware:
    """Reads an inbound X-Request-ID or mints one, and echoes it on the response.

    A single id therefore threads the access log, every downstream log line, and
    the client-visible response header — which is what makes a request debuggable.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.headers.get(CORRELATION_HEADER)
        correlation_id = incoming or uuid.uuid4().hex
        token = correlation_id_var.set(correlation_id)
        request.correlation_id = correlation_id
        try:
            response = self.get_response(request)
        finally:
            correlation_id_var.reset(token)
        response[CORRELATION_HEADER] = correlation_id
        return response


class RequestLoggingMiddleware:
    """Emits one JSON access log line with method, path, status and duration."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        started = time.monotonic()
        response = self.get_response(request)
        duration_ms = round((time.monotonic() - started) * 1000, 2)
        user = getattr(request, "user", None)
        logger.info(
            "request",
            extra={
                "method": request.method,
                "path": request.path,
                "status": getattr(response, "status_code", 0),
                "duration_ms": duration_ms,
                "user_id": str(user.id) if getattr(user, "is_authenticated", False) else None,
            },
        )
        return response

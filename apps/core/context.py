"""Request-scoped context values (currently the correlation id)."""
from contextvars import ContextVar

correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)

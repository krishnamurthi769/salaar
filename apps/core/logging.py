"""Structured JSON logging with correlation-id propagation.

Two rules this module exists to enforce:

  * **Every structured field survives.** The formatter emits whatever a caller puts
    in `extra`, rather than an allow-list — otherwise a field you logged carefully
    is silently dropped and your dashboards are empty for reasons nobody can see.
  * **A caller cannot crash the logger.** `Logger.makeRecord` raises `KeyError` if
    an `extra` key collides with a reserved `LogRecord` attribute (`created`,
    `name`, `message`, `module`, …). `log_extra` nests those instead.
"""
import json
import logging

from apps.core.context import correlation_id_var

# Attributes every LogRecord already has. Passing one of these in `extra` raises.
RESERVED_LOG_KEYS = frozenset({
    "name", "msg", "args", "levelname", "levelno", "pathname", "filename", "module",
    "exc_info", "exc_text", "stack_info", "lineno", "funcName", "created", "msecs",
    "relativeCreated", "thread", "threadName", "processName", "process", "message",
    "asctime", "taskName",
})


def log_extra(**fields) -> dict:
    """Build a safe `extra` dict.

    Reserved keys are moved into a nested `data` object rather than dropped, so the
    value is still there to read:

        >>> log_extra(event="x", created=3)
        {'event': 'x', 'data': {'created': 3}}
    """
    safe: dict = {}
    nested: dict = {}
    for key, value in fields.items():
        if key in RESERVED_LOG_KEYS:
            nested[key] = value
        else:
            safe[key] = value
    if nested:
        safe["data"] = nested
    return safe


class CorrelationIdFilter(logging.Filter):
    """Attaches the current correlation id to every record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = correlation_id_var.get(None)
        return True


_STANDARD_ATTRS = frozenset(vars(logging.makeLogRecord({}))) | {
    "message", "asctime", "correlation_id", "taskName",
}


class JsonFormatter(logging.Formatter):
    """One JSON object per line, carrying every field the caller supplied."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "correlation_id": getattr(record, "correlation_id", None),
        }
        for key, value in record.__dict__.items():
            if key in _STANDARD_ATTRS or key.startswith("_"):
                continue
            payload[key] = value
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)

"""Logging must never crash a caller, and must never silently drop a field."""
import json
import logging
import pathlib
import re

import pytest

from apps.core.logging import RESERVED_LOG_KEYS, JsonFormatter, log_extra

REPO = pathlib.Path(__file__).resolve().parents[3]


def test_reserved_keys_are_nested_rather_than_passed_through():
    extra = log_extra(event="x", created=3, name="n")
    assert extra["event"] == "x"
    assert extra["data"] == {"created": 3, "name": "n"}
    assert not (RESERVED_LOG_KEYS & set(extra))


def test_log_extra_leaves_ordinary_keys_alone():
    assert log_extra(event="x", source="feed", documents=4) == {
        "event": "x", "source": "feed", "documents": 4
    }


def test_logging_a_reserved_key_directly_raises():
    """The failure this helper exists to prevent."""
    logger = logging.getLogger("test.reserved")
    with pytest.raises(KeyError):
        logger.info("x", extra={"created": 1})


def test_log_extra_makes_that_call_safe():
    logger = logging.getLogger("test.safe")
    logger.info("x", extra=log_extra(event="e", created=1, name="n"))


def test_the_formatter_emits_every_supplied_field():
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "hello", None, None)
    record.event = "source_refreshed"
    record.source = "ecosystem"
    record.documents = 4
    record.data = {"created": 1}
    payload = json.loads(JsonFormatter().format(record))
    assert payload["msg"] == "hello"
    assert payload["event"] == "source_refreshed"
    assert payload["source"] == "ecosystem"
    assert payload["documents"] == 4
    assert payload["data"] == {"created": 1}


def test_no_log_call_in_the_codebase_passes_a_reserved_key_literally():
    """A regression guard: the common way this bug gets written."""
    offenders = []
    pattern = re.compile(r"extra\s*=\s*\{([^}]*)\}", re.DOTALL)
    for path in sorted((REPO / "apps").rglob("*.py")):
        if any(part.startswith("test") for part in path.parts):
            continue
        text = path.read_text(encoding="utf-8")
        for match in pattern.finditer(text):
            for key in re.findall(r'"([a-z_]+)"\s*:', match.group(1)):
                if key in RESERVED_LOG_KEYS:
                    offenders.append(f"{path.relative_to(REPO)}: {key}")
    assert not offenders, offenders

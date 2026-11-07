"""Structured output: pull JSON out of a model response and validate it.

Machine-consumed steps must not be free text. We validate against a small JSON
Schema subset rather than pulling in a dependency, and the same validator is used
in tests.
"""
from __future__ import annotations

import json
import re
from typing import Any

from apps.llm.errors import SchemaValidationError

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def extract_json(text: str) -> Any:
    """Return the first JSON value in `text`, tolerating code fences and prose."""
    candidate = text.strip()
    fenced = _FENCE.search(candidate)
    if fenced:
        candidate = fenced.group(1).strip()
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        pass
    # Fall back to the outermost {...} or [...]
    for opener, closer in (("{", "}"), ("[", "]")):
        start = candidate.find(opener)
        end = candidate.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(candidate[start : end + 1])
            except json.JSONDecodeError:
                continue
    raise SchemaValidationError("No JSON object could be found in the model response.")


_TYPE_MAP = {
    "object": dict,
    "array": list,
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
}


def _check(value: Any, schema: dict, path: str, errors: list[str]) -> None:
    expected = schema.get("type")
    if expected:
        python_type = _TYPE_MAP.get(expected)
        if python_type and not isinstance(value, python_type):
            errors.append(f"{path}: expected {expected}, got {type(value).__name__}")
            return
        if expected == "integer" and isinstance(value, bool):
            errors.append(f"{path}: expected integer, got boolean")
            return
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} is not one of {schema['enum']}")
    if expected == "object":
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: missing required property '{key}'")
        for key, sub in schema.get("properties", {}).items():
            if key in value:
                _check(value[key], sub, f"{path}.{key}", errors)
    if expected == "array" and "items" in schema:
        for i, item in enumerate(value):
            _check(item, schema["items"], f"{path}[{i}]", errors)


def validate(value: Any, schema: dict) -> Any:
    """Validate `value` against a JSON Schema subset; raise SchemaValidationError."""
    errors: list[str] = []
    _check(value, schema, "$", errors)
    if errors:
        raise SchemaValidationError("; ".join(errors[:5]))
    return value


def validate_text(text: str, schema: dict) -> Any:
    return validate(extract_json(text), schema)

"""A dialect-aware vector column.

On PostgreSQL the column is a native `vector` (pgvector), so ANN search uses the
`<=>` operator. Everywhere else (the test suite) it is stored as JSON text and
similarity is computed in Python. The field is the only place that knows the
difference, so the rest of the code is backend-agnostic.
"""
from __future__ import annotations

import json

from django.db import models


class VectorField(models.Field):
    def __init__(self, dimensions: int | None = None, *args, **kwargs):
        self.dimensions = dimensions
        super().__init__(*args, **kwargs)

    def db_type(self, connection):
        if connection.vendor == "postgresql":
            # pgvector refuses to build an HNSW index on a column with no dimension
            # ("column does not have dimensions"), so the size has to be declared here.
            # It also makes a mismatched embedding fail loudly at insert rather than
            # silently storing a vector nobody can search.
            if self.dimensions:
                return f"vector({self.dimensions})"
            return "vector"
        return "text"

    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        if self.dimensions is not None:
            kwargs["dimensions"] = self.dimensions
        return name, path, args, kwargs

    def from_db_value(self, value, expression, connection):
        if value is None:
            return None
        if isinstance(value, (list, tuple)):
            return [float(x) for x in value]
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return None
            return [float(x) for x in json.loads(value)]
        return [float(x) for x in value]  # pragma: no cover - driver specific

    def to_python(self, value):
        if value is None or isinstance(value, list):
            return value
        if isinstance(value, str):
            return [float(x) for x in json.loads(value)]
        return [float(x) for x in value]

    def get_prep_value(self, value):
        if value is None:
            return None
        # PostgreSQL's vector input format is `[1,2,3]`, which is also valid JSON,
        # so one representation serves both backends.
        return json.dumps([float(x) for x in value])

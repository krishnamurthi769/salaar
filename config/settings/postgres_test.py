"""The test suite, against PostgreSQL instead of SQLite.

Every test in this project ran on SQLite for months, which is a different database with
different semantics: no real types, no `ON CONFLICT` guarantees, silent truncation instead
of an error, and a JSON field that is a text column underneath. A suite that only ever
touched SQLite proved the code worked on SQLite.

Run it with:

    python -m pytest -p no:cacheprovider --ds=config.settings.postgres_test

`TEST_DATABASE_URL` must point at a server. `pgserver` is enough for a laptop or CI:

    import pgserver; pgserver.get_server("/tmp/pgdata").get_uri()
"""
from __future__ import annotations

import os

from .base import *  # noqa: F403

DEBUG = False
SECRET_KEY = "test-key-not-a-secret"

_url = os.environ.get("TEST_DATABASE_URL")

# Settings are imported before any conftest runs, so the server has to be started here
# or not at all. `SALAAR_PG=1` means "bring your own": pgserver ships the binaries.
if not _url and os.environ.get("SALAAR_PG"):
    try:
        import pathlib

        import pgserver

        _dir = pathlib.Path(os.environ.get("SALAAR_PG_DIR", "/scratch/work/pgdata"))
        _dir.mkdir(parents=True, exist_ok=True)
        _url = pgserver.get_server(str(_dir)).get_uri()
        os.environ["TEST_DATABASE_URL"] = _url
    except ImportError:  # pragma: no cover - only when pgserver is absent
        pass

if not _url:
    raise RuntimeError(
        "TEST_DATABASE_URL is not set. Either set SALAAR_PG=1 (needs `pip install pgserver`),\n"
        "or point it at a server:\n"
        "  export TEST_DATABASE_URL=postgresql://postgres:@/postgres?host=/tmp/pgdata"
    )

DATABASES = {
    "default": {
        **env.db_url_config(_url),  # noqa: F405
        # Each test runs in its own transaction; a lingering connection would keep the
        # database locked between runs.
        "CONN_MAX_AGE": 0,
        "ATOMIC_REQUESTS": False,
    }
}

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # speed only
CELERY_TASK_ALWAYS_EAGER = True
REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"] = {  # noqa: F405
    "anon": "10000/min", "user": "10000/min",
}
SOURCE_FETCH_ALLOW_PRIVATE = True

# Postgres is strict about what a transaction can see; keep the same isolation as
# production rather than loosening it to make a test pass.
DATABASES["default"].setdefault("OPTIONS", {})

# PostgreSQL takes concurrent writers, so the parallel fan-out is testable here and not
# on SQLite. This is the configuration production actually runs.
AGENTS_MAX_CONCURRENCY = 4

"""Specialists should work at the same time when the database allows it.

Every answer used to run its specialists one after another — four at ~2s each is eight
seconds of waiting before the composer starts, which is most of why an answer felt slow.
The ceiling of 1 existed because SQLite refuses concurrent writers, but it applied in
production too, where PostgreSQL has no such problem.
"""
from __future__ import annotations

from apps.agents.runtime import RunContext


class TestTheCeiling:
    def test_sqlite_stays_serial(self):
        """SQLite refuses concurrent writers — a test that races is a test that flakes."""
        from config.settings import test as test_settings

        assert test_settings.AGENTS_MAX_CONCURRENCY == 1

    def test_postgres_goes_parallel(self):
        """The configuration production actually runs."""
        source = (
            __import__("pathlib").Path("config/settings/postgres_test.py").read_text()
        )
        assert "AGENTS_MAX_CONCURRENCY = 4" in source

    def test_the_setting_is_what_the_runtime_uses(self):
        ctx = RunContext(
            run=None, router=None, worker_max_tokens=100, token_budget=1000,
            max_rework=1, max_iterations=5,
        )
        # default on this settings module is the SQLite ceiling
        assert ctx.max_concurrency == 1

    def test_it_can_be_raised_per_run(self):
        ctx = RunContext(
            run=None, router=None, worker_max_tokens=100, token_budget=1000,
            max_rework=1, max_iterations=5, max_concurrency=4,
        )
        assert ctx.max_concurrency == 4


class TestItReachesTheGraph:
    def test_the_graph_is_configured_with_the_ceiling(self, monkeypatch):
        """The value must reach `graph.stream`, not sit in a settings file unread."""
        from apps.agents import runtime

        captured = {}

        class FakeGraph:
            def stream(self, state, config, stream_mode=None):
                captured["config"] = config
                return iter([])

        monkeypatch.setattr(runtime, "build_graph", lambda ctx, order: FakeGraph())
        ctx = RunContext(
            run=None, router=None, worker_max_tokens=100, token_budget=1000,
            max_rework=1, max_iterations=5, max_concurrency=4,
        )
        ctx.checkpoint = lambda snapshot: None
        list(runtime.run_graph(ctx, {"workers": ["a", "b"]}))
        assert captured["config"]["max_concurrency"] == 4

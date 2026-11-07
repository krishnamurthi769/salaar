"""The project must run on the Python people actually have.

`apps/llm/retry.py` used a PEP 695 generic — `def call_with_retries[T](` — which is
Python 3.12 syntax. It passed every test here because this environment is 3.12. On the
user's 3.11 venv it raised `SyntaxError: expected '('` on every command, including
`migrate`, so nothing ran at all.
"""
import re
from pathlib import Path

from django.conf import settings

ROOT = Path(settings.BASE_DIR)


class TestPythonVersion:
    def test_the_linter_targets_the_minimum_supported_version(self):
        """Ruff's target is what catches syntax newer than the floor. It said py312 when
        the bug shipped, so nothing flagged it."""
        config = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        target = re.search(r'target-version\s*=\s*"(py\d+)"', config)
        assert target, "ruff must declare a target version"
        assert target.group(1) == "py311", (
            f"target is {target.group(1)}; raise it only after dropping 3.11 support"
        )

    def test_the_minimum_python_is_declared(self):
        config = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        assert re.search(r'requires-python\s*=\s*">=3\.11"', config)

    def test_no_pep695_generics(self):
        """`def f[T](` and `class C[T]:` need 3.12. Use TypeVar instead."""
        pattern = re.compile(r"^\s*(?:def|class)\s+\w+\[", re.MULTILINE)
        offenders = [
            path.relative_to(ROOT)
            for path in (ROOT / "apps").rglob("*.py")
            if "migrations" not in path.parts and pattern.search(path.read_text(encoding="utf-8"))
        ]
        assert not offenders, f"Python 3.12-only syntax in: {offenders}"

    def test_the_retry_helper_still_works(self):
        """The function that broke, exercised through its public contract."""
        from apps.llm.retry import call_with_retries

        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] < 2:
                raise _retryable()
            return "ok"

        assert call_with_retries(flaky, attempts=3, sleep=lambda _s: None) == "ok"
        assert calls["n"] == 2


def _retryable():
    from apps.llm.errors import ProviderTimeout

    return ProviderTimeout("transient")

"""The doctor command.

Every "I cannot see the feature" report has had one of three causes: an older copy of the
folder, a cached browser, or the server running from elsewhere. The doctor answers the
first in one screen so it stops being a guess.
"""
from __future__ import annotations

import pytest
from django.core.management import call_command

pytestmark = pytest.mark.django_db


def test_it_lists_every_expected_file(capsys):
    call_command("doctor")
    out = capsys.readouterr().out
    for name in ("frontend/index.html", "apps/ops/alerts.py", "apps/knowledge/index.py"):
        assert name in out


def test_it_reports_a_complete_install(capsys):
    call_command("doctor")
    out = capsys.readouterr().out
    assert "Everything is here" in out
    assert "MISS" not in out


def test_it_names_a_missing_file_and_says_what_to_do(capsys, settings, tmp_path, monkeypatch):
    """The message must tell someone what to do, not just that something is wrong."""
    monkeypatch.setattr(settings, "BASE_DIR", tmp_path)
    call_command("doctor")
    out = capsys.readouterr().out
    assert "MISS" in out
    assert "OLDER copy" in out
    assert "Extract the latest" in out

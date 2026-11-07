"""The check-in, and the three rules that keep it from becoming a firehose.

1. Most runs say nothing.
2. It cannot act — the initiator caps it at read-only.
3. It proposes; the person decides.
"""
from __future__ import annotations

import pytest

from apps.agents.tools import Initiator, Risk, ToolPolicy
from apps.knowledge.models import Document
from apps.routines.engine import run
from apps.routines.models import Finding, Routine
from apps.routines.tasks import run_check_ins

pytestmark = pytest.mark.django_db


@pytest.fixture
def routine(user):
    return Routine.objects.create(owner=user, kind=Routine.Kind.DEADLINES, enabled=True)


def index(user, title: str) -> Document:
    return Document.objects.create(
        owner=user, title=title, status=Document.Status.INDEXED)


class TestItStaysQuiet:
    def test_it_says_something_once_then_goes_quiet(self, routine):
        """The real contract.

        The first run reports what is genuinely due — there is always a TDS or GST date
        within a month, and that is worth knowing. After that it must be silent, because a
        check-in that repeats itself every week is one nobody reads.
        """
        first = run(routine)
        assert first["findings"] >= 1, "a business in India always has a date coming"
        assert Finding.objects.count() >= 1

        second = run(routine)
        assert second["findings"] == 0, "it repeated a deadline it had already reported"

        third = run(routine)
        assert third["findings"] == 0

    def test_it_does_not_re_read_the_same_documents(self, user):
        """The old document check: still works, still moves its watermark."""
        from apps.routines.models import Routine as R

        old = R.objects.create(owner=user, kind=R.Kind.DOCUMENTS, enabled=True)
        index(user, "Rent agreement")
        assert run(old)["findings"] == 1
        assert run(old)["findings"] == 0, "the watermark did not move — it would repeat itself"

    def test_a_disabled_routine_does_nothing(self, user):
        off = Routine.objects.create(owner=user, enabled=False)
        result = run(off)
        assert result["ran"] is False
        assert Finding.objects.count() == 0

    def test_a_dump_is_capped(self, routine, user):
        for i in range(6):
            index(user, f"Doc {i}")
        assert run(routine)["findings"] <= 3, (
            "a check-in that lists everything is not a check-in"
        )


class TestItProposesNotActs:
    def test_a_card_says_what_is_due_and_when(self, routine, user):
        """The whole point: a date, how far away it is, and what it costs if missed."""
        run(routine)
        finding = Finding.objects.first()
        assert finding is not None, "a business in India always has a statutory date coming"
        assert "due" in finding.title.lower() or "away" in finding.title.lower()
        assert finding.suggestion, "a card with nothing to start is a dead end"
        assert finding.status == Finding.Status.NEW

    def test_a_routine_cannot_write_even_if_asked_to(self):
        """The initiator caps privilege by construction, not by configuration."""
        policy = ToolPolicy(initiator=Initiator.ROUTINE, granted=Risk.PROMPT)
        assert policy.granted is Risk.READ_ONLY
        verdict = policy.decide("fetch_url", {"url": "https://example.com"})
        assert verdict.allowed, "reading is fine"

    def test_a_routine_is_below_a_user_chat(self):
        user_policy = ToolPolicy(initiator=Initiator.USER_CHAT, granted=Risk.PROMPT)
        routine_policy = ToolPolicy(initiator=Initiator.ROUTINE, granted=Risk.PROMPT)
        assert routine_policy.granted is not user_policy.granted


class TestTheSchedule:
    def test_it_runs_every_enabled_routine(self, routine, user):
        result = run_check_ins()
        assert result["ran"] == 1
        assert result["findings"] >= 1

    def test_one_broken_routine_does_not_stop_the_others(self, routine, monkeypatch):
        from apps.accounts.models import User

        # A second account, because a routine is unique per (owner, kind).
        other_user = User.objects.create_user(email="second@example.com",
                                              password="correct-horse-battery-staple-42")
        other = Routine.objects.create(owner=other_user, kind=Routine.Kind.DEADLINES,
                                       enabled=True)
        real_run = run

        def explode(target):
            if target.pk == routine.pk:
                raise RuntimeError("boom")
            return real_run(target)

        monkeypatch.setattr("apps.routines.engine.run", explode)
        result = run_check_ins()
        assert result["ran"] == 1, (
            f"the healthy routine should still have run; got {result}"
        )
        assert other.pk != routine.pk


class TestTheEndpoint:
    def test_the_default_is_off(self, auth_client):
        body = auth_client.get("/v1/routines").json()
        assert body["routine"]["enabled"] is False
        assert body["findings"] == []

    def test_it_can_be_turned_on(self, auth_client):
        response = auth_client.post("/v1/routines", {"enabled": True}, format="json")
        assert response.json()["enabled"] is True
        assert auth_client.get("/v1/routines").json()["routine"]["enabled"] is True

    def test_a_finding_can_be_dismissed_and_does_not_come_back(self, auth_client, routine):
        """Dismissing is a decision. A check-in that re-raises it has not listened."""
        run(routine)
        before = len(auth_client.get("/v1/routines").json()["findings"])
        assert before >= 1
        for finding in Finding.objects.filter(status=Finding.Status.NEW):
            auth_client.delete("/v1/routines", {"id": str(finding.id)}, format="json")
        assert auth_client.get("/v1/routines").json()["findings"] == []

        run(routine)
        assert auth_client.get("/v1/routines").json()["findings"] == [], (
            "a dismissed deadline was raised again"
        )

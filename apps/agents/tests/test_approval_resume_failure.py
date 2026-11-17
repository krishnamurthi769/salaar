"""PROD-EMBED-01 Part B: the approval endpoint's undefined `logger`.

When resuming an approved run fails, `ApprovalDecisionView.post` logs a warning. The module never defined `logger`,
so that path raised NameError and the founder got a 500 although the approval was saved. It must answer 200 with
`run_resumed: false`, keep the approval, and log the warning.
"""
import logging
import uuid

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.agents.models import ActionApproval, AgentRun, RunStatus

pytestmark = pytest.mark.django_db


def test_a_failed_resume_after_approval_is_logged_not_a_500(monkeypatch, caplog):
    user = get_user_model().objects.create_user(email=f"owner-{uuid.uuid4().hex[:6]}@example.com",
                                                password="x" * 12)
    run = AgentRun.objects.create(owner=user, goal="Send the quote", status=RunStatus.AWAITING_HUMAN)
    approval = ActionApproval.objects.create(run=run, tool="send_email", action="email the landlord",
                                             arguments={"to": "landlord"}, risk="high")

    def broken_resume(self, run):
        raise RuntimeError("orchestrator unavailable")

    monkeypatch.setattr("apps.agents.orchestrator.AgentOrchestrator.resume", broken_resume)
    client = APIClient()
    client.force_authenticate(user)

    with caplog.at_level(logging.WARNING, logger="salaar.agents"):
        response = client.post(f"/v1/approvals/{approval.id}/decision",
                               {"decision": "approved", "resume": True}, format="json")

    assert response.status_code == 200, response.content
    assert response.json()["run_resumed"] is False
    approval.refresh_from_db()
    assert approval.status == ActionApproval.Status.APPROVED
    assert any("could not resume run" in record.getMessage() for record in caplog.records)

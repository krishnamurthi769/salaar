"""Sprint 3 Remediation Regression Tests:
- Action Approval Card rich evidence and context.
- Safe pause-and-resume lifecycle on approval decisions.
- Idempotency and permission checks on approval endpoints.
"""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.urls import reverse
import pytest
from rest_framework.test import APIClient

from apps.agents.models import ActionApproval, AgentRun, RunStatus
from apps.agents.views import ActionApprovalSerializer
from apps.organisations.models import default_organization_for

User = get_user_model()


@pytest.mark.django_db
def test_action_approval_serializer_rich_fields():
    user = User.objects.create_user(email="founder_appr@salaar.ai", password="password123")
    org = default_organization_for(user)

    run = AgentRun.objects.create(
        owner=user,
        organization=org,
        goal="Launch cloud kitchen in Hyderabad",
        status=RunStatus.AWAITING_HUMAN,
        plan=[{"node": "research"}],
        state={
            "evidence": [
                {"title": "GHMC Trade License Guidelines", "source": "ghmc.gov.in", "text": "Requires kitchen safety inspection"},
            ]
        },
    )

    approval = ActionApproval.objects.create(
        run=run,
        tool="fetch_url",
        action="Fetch external compliance requirements",
        arguments={"url": "https://ghmc.gov.in/trade-license"},
        risk="workspace_write",
    )

    data = ActionApprovalSerializer(approval).data

    assert data["id"] == str(approval.id)
    assert data["tool"] == "fetch_url"
    assert "https://ghmc.gov.in" in data["what_salaar_wants_to_do"]
    assert "workspace_write" in data["why_required"]
    assert "consequences_if_approved" in data
    assert "consequences_if_rejected" in data
    assert len(data["evidence"]) >= 1
    assert data["evidence"][0]["title"] == "GHMC Trade License Guidelines"


@pytest.mark.django_db
def test_approval_decision_resumes_paused_run():
    user = User.objects.create_user(email="decide_user@salaar.ai", password="password123")
    org = default_organization_for(user)
    client = APIClient()
    client.force_authenticate(user=user)

    run = AgentRun.objects.create(
        owner=user,
        organization=org,
        goal="Analyze budget",
        status=RunStatus.AWAITING_HUMAN,
        plan=[{"node": "research"}],
    )

    approval = ActionApproval.objects.create(
        run=run,
        tool="calculator",
        action="Calculate CapEx",
        arguments={"expression": "85000 + 55000 + 35000"},
        risk="read_only",
    )

    url = reverse("approval-decision", kwargs={"pk": approval.id})
    res = client.post(url, {"decision": "approved", "async": True}, format="json")

    assert res.status_code == 200
    approval.refresh_from_db()
    assert approval.status == ActionApproval.Status.APPROVED
    assert approval.decision_by == user

    run.refresh_from_db()
    assert run.status in (RunStatus.RUNNING, RunStatus.DONE, "done")


@pytest.mark.django_db
def test_approval_rejection_marks_run_interrupted():
    user = User.objects.create_user(email="reject_user@salaar.ai", password="password123")
    org = default_organization_for(user)
    client = APIClient()
    client.force_authenticate(user=user)

    run = AgentRun.objects.create(
        owner=user,
        organization=org,
        goal="Dangerous external action",
        status=RunStatus.AWAITING_HUMAN,
        plan=[{"node": "research"}],
    )

    approval = ActionApproval.objects.create(
        run=run,
        tool="dangerous_tool",
        action="Transfer funds",
        arguments={"amount": 100000},
        risk="workspace_write",
    )

    url = reverse("approval-decision", kwargs={"pk": approval.id})
    res = client.post(url, {"decision": "rejected", "reason": "Too risky for phase 1"}, format="json")

    assert res.status_code == 200
    approval.refresh_from_db()
    assert approval.status == ActionApproval.Status.REJECTED
    assert approval.decision_reason == "Too risky for phase 1"

    run.refresh_from_db()
    assert run.status == RunStatus.INTERRUPTED
    assert "rejected by" in run.error.lower()


@pytest.mark.django_db
def test_approval_decision_idempotent():
    user = User.objects.create_user(email="idempotent_user@salaar.ai", password="password123")
    org = default_organization_for(user)
    client = APIClient()
    client.force_authenticate(user=user)

    run = AgentRun.objects.create(
        owner=user,
        organization=org,
        goal="Idempotency test",
        status=RunStatus.AWAITING_HUMAN,
    )

    approval = ActionApproval.objects.create(
        run=run,
        tool="test_tool",
        status=ActionApproval.Status.APPROVED,
        decision_by=user,
    )

    url = reverse("approval-decision", kwargs={"pk": approval.id})
    res = client.post(url, {"decision": "approved"}, format="json")
    assert res.status_code == 200
    assert res.json()["status"] == "approved"

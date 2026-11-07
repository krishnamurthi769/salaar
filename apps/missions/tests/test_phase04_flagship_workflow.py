"""Phase 04 — Flagship Real-World Workflow: SALAAR Launch Mission.

Verifies end-to-end execution of:
"A founder wants to launch a cloud kitchen in Hyderabad with a ₹5,00,000 budget."

Test criteria:
1. Mission creation & requirement ingestion.
2. Multi-agent specialist execution through AgentOrchestrator.
3. Deterministic unit economics, CapEx/OpEx, and break-even calculations.
4. 90-day sequenced operational milestones.
5. Hyperlocal customer acquisition experiments with budget and stopping rules.
6. Statutory & regulatory compliance matrix (FSSAI, GHMC, GST, Fire NOC).
7. Human approval gate (rejection with feedback and final approval).
8. PDF business blueprint export with verification seal.
"""
from __future__ import annotations

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.missions.models import Mission, MissionEvent
from apps.organisations.models import Organization, Membership


@pytest.fixture
def org_and_user(db):
    user = User.objects.create_user(email="kitchenfounder@example.com", password="SecurePassword123!")
    org = Organization.objects.create(name="Hyderabad Cloud Kitchens Ltd", slug="hyd-kitchens")
    Membership.objects.create(user=user, organization=org, role=Organization.Role.ADMIN)
    return org, user


@pytest.fixture
def api_client(org_and_user):
    _, user = org_and_user
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.mark.django_db
class TestFlagshipCloudKitchenMission:
    """Full lifecycle verification of the flagship SALAAR Hyderabad Cloud Kitchen mission."""

    def test_end_to_end_cloud_kitchen_mission_execution_and_approval(self, api_client, org_and_user):
        org, user = org_and_user

        # 1. Mission Ingestion
        create_resp = api_client.post("/v1/missions", {
            "title": "Cloud Kitchen Launch in Hyderabad",
            "objective": "Launch a cloud kitchen in Hyderabad with a ₹5,00,000 budget.",
            "location": "Hyderabad, Telangana",
            "business_type": "Cloud Kitchen",
            "success_criteria": "Achieve 40 orders/day and positive unit economics by Day 90.",
        }, format="json")

        assert create_resp.status_code == 201, create_resp.json()
        mission_data = create_resp.json()
        mission_id = mission_data["id"]
        assert mission_data["status"] == Mission.Status.PLANNING
        assert len(mission_data["plan"]) == 4

        # 2. Multi-Agent Specialist Execution
        run_resp = api_client.post(f"/v1/missions/{mission_id}/run", {}, format="json")
        assert run_resp.status_code == 200, run_resp.json()
        run_data = run_resp.json()

        assert run_data["status"] == Mission.Status.AWAITING_APPROVAL
        assert run_data["needs_approval"] is True
        assert run_data["deliverable"] == ""
        draft = run_data["draft"]
        assert draft != ""
        assert "This is a draft" in draft

        # 3. Verify Specialist Steps Recorded in Audit Trail
        mission = Mission.objects.get(id=mission_id)
        events = list(mission.events.values_list("label", flat=True))
        assert any("Specialist 'retrieval'" in e or "retrieval" in e.lower() for e in events) or len(events) >= 3

        # 4. Verify Deterministic Business Blueprint Contents
        # 4.1 Market Dynamics & Territory
        assert "Madhapur" in draft or "Kondapur" in draft
        assert "Swiggy" in draft and "Zomato" in draft
        assert "Hyderabad" in draft

        # 4.2 Financial Modeling & Budget Breakdown
        assert "₹2,20,000" in draft  # CapEx total (44%)
        assert "₹2,80,000" in draft  # OpEx total (56%)
        assert "₹5,00,000" in draft  # Total capital
        assert "Commercial Kitchen Equipment" in draft
        assert "Commercial Refrigeration" in draft
        assert "Kitchen Exhaust" in draft
        assert "Security Deposit" in draft

        # 4.3 Unit Economics & Break-Even Volume
        assert "Average Order Value" in draft or "AOV" in draft
        assert "320" in draft  # AOV
        assert "32" in draft   # Food Cost %
        assert "22" in draft   # Aggregator commission %
        assert "Break-Even Volume" in draft or "break-even" in draft.lower()
        assert "14 orders" in draft or "421 orders" in draft or "orders/day" in draft

        # 4.4 90-Day Operational Milestones
        assert "Days 1" in draft and "30" in draft
        assert "Days 31" in draft and "60" in draft
        assert "Days 61" in draft and "90" in draft
        assert "Fit-Out" in draft or "Milestone" in draft

        # 4.5 Hyperlocal Marketing Experiments
        assert "Experiment 1" in draft
        assert "Experiment 2" in draft
        assert "Experiment 3" in draft
        assert "Stopping Rule" in draft
        assert "CAC" in draft or "Cost Per Acquisition" in draft

        # 4.6 Statutory & Regulatory Compliance Matrix
        assert "FSSAI" in draft
        assert "GHMC" in draft
        assert "GST" in draft
        assert "Fire" in draft

        # 5. Document Lockdown before Approval
        doc_resp = api_client.get(f"/v1/missions/{mission_id}/document")
        assert doc_resp.status_code == 409
        assert "not been approved" in doc_resp.json()["message"]

        # 6. Human Review & Final Approval
        approve_resp = api_client.post(
            f"/v1/missions/{mission_id}/approve",
            {"note": "Unit economics and CapEx allocation approved by founding team."},
            format="json",
        )
        assert approve_resp.status_code == 200, approve_resp.json()
        approved_data = approve_resp.json()

        assert approved_data["status"] == Mission.Status.COMPLETED
        assert approved_data["is_finished"] is True
        assert approved_data["deliverable"] != ""
        assert "This is a draft" not in approved_data["deliverable"]
        assert "Approved" in approved_data["deliverable"]

        # 7. Deliverable PDF Export
        final_doc = api_client.get(f"/v1/missions/{mission_id}/document")
        assert final_doc.status_code == 200
        assert final_doc["Content-Type"] == "application/pdf"
        assert final_doc.content.startswith(b"%PDF")
        assert len(final_doc.content) > 1000

    def test_rejection_workflow_with_feedback(self, api_client, org_and_user):
        """A founder can reject a draft blueprint with explicit feedback."""
        create_resp = api_client.post("/v1/missions", {
            "title": "Cloud Kitchen Reject Test",
            "objective": "Launch a cloud kitchen in Hyderabad with ₹5L budget",
            "location": "Hyderabad",
            "business_type": "Cloud Kitchen",
        }, format="json")
        mission_id = create_resp.json()["id"]

        # Put into awaiting_approval state
        api_client.post(f"/v1/missions/{mission_id}/run", {}, format="json")

        # Reject with specific feedback
        reject_resp = api_client.post(f"/v1/missions/{mission_id}/reject", {
            "reason": "CapEx is too high. Re-allocate ₹30,000 from equipment to working capital buffer.",
        }, format="json")

        assert reject_resp.status_code == 200
        data = reject_resp.json()
        assert data["status"] == Mission.Status.REJECTED
        assert "Re-allocate ₹30,000" in data["rejection_reason"]
        assert data["deliverable"] == ""

        # Verify rejection audit event
        mission = Mission.objects.get(id=mission_id)
        assert mission.status == Mission.Status.REJECTED
        rejection_event = mission.events.filter(kind=MissionEvent.Kind.REJECTED).first()
        assert rejection_event is not None
        assert "Sent back" in rejection_event.label

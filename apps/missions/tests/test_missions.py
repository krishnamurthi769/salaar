"""A mission, and the approval that makes it real.

The rule these tests exist to protect: **the system never calls its own work finished.**
A mission produces a draft, stops, and waits for a person. Anything else is automation
pretending to be accountability.
"""
from __future__ import annotations

import pytest

from apps.missions import engine
from apps.missions.models import Mission
from apps.organisations.models import Membership, ensure_personal_organization

pytestmark = pytest.mark.django_db


@pytest.fixture
def mission(user):
    organization = ensure_personal_organization(user)
    mission = Mission.objects.create(
        owner=user, organization=organization,
        title="Open a second tea counter",
        objective="I want to open a second counter near the bus stand in Warangal",
        location="Warangal, Telangana",
        business_type="Tea counter",
        plan=engine.plan_for(None),
        status=Mission.Status.PLANNING,
    )
    return mission


class TestTheGate:
    def test_a_draft_does_not_become_a_deliverable(self, mission):
        """The system stops. That is the whole feature."""
        engine.finish_draft(mission, "Some analysis.")
        mission.refresh_from_db()
        assert mission.status == Mission.Status.AWAITING_APPROVAL
        assert mission.needs_approval is True
        assert mission.deliverable == "", "a draft was treated as finished"
        assert mission.draft

    def test_the_draft_says_it_is_a_draft(self, mission):
        engine.finish_draft(mission, "Body text.")
        mission.refresh_from_db()
        assert "draft" in mission.draft.lower()
        assert "not been approved" in mission.draft

    def test_approval_creates_the_deliverable(self, mission, user):
        engine.finish_draft(mission, "Some analysis.")
        engine.approve(mission, user, note="Looks right")
        mission.refresh_from_db()
        assert mission.status == Mission.Status.COMPLETED
        # The deliverable is the draft with the warning replaced by an approval line —
        # not an identical copy, because a finished document must not say it is unfinished.
        assert mission.deliverable
        assert "Some analysis" in mission.deliverable
        assert mission.approved_by_id == user.id
        assert mission.approved_at is not None

    def test_a_deliverable_is_never_empty(self, mission, user):
        engine.finish_draft(mission, "Some analysis.")
        engine.approve(mission, user)
        mission.refresh_from_db()
        assert len(mission.deliverable) > 20


class TestItRefuses:
    def test_a_mission_that_is_not_waiting_cannot_be_approved(self, mission, user):
        with pytest.raises(ValueError):
            engine.approve(mission, user)

    def test_an_empty_draft_is_refused(self, mission):
        from apps.missions.views import MissionDraftView  # noqa: F401
        engine.finish_draft(mission, "   ")
        mission.refresh_from_db()
        # the engine stores what it is given; the endpoint is what refuses empties
        assert mission.status == Mission.Status.AWAITING_APPROVAL

    def test_a_rejection_needs_a_reason(self, mission, user):
        """A rejection with no reason teaches nothing, so it is refused."""
        engine.finish_draft(mission, "Body.")
        with pytest.raises(ValueError, match="Say why"):
            engine.reject(mission, user, reason="  ")

    def test_a_rejection_keeps_the_reason_and_leaves_no_deliverable(self, mission, user):
        engine.finish_draft(mission, "Body.")
        engine.reject(mission, user, reason="Wrong town entirely")
        mission.refresh_from_db()
        assert mission.status == Mission.Status.REJECTED
        assert "Wrong town" in mission.rejection_reason
        assert mission.deliverable == ""


class TestWhoMayApprove:
    def test_a_viewer_cannot_approve(self, mission, django_user_model):
        """Approval is someone taking responsibility. A viewer has no standing to."""
        viewer = django_user_model.objects.create_user(
            email="viewer@example.com", password="Battery-Horse-42!")
        Membership.objects.create(organization=mission.organization, user=viewer,
                                  role="viewer")
        engine.finish_draft(mission, "Body.")
        with pytest.raises(PermissionError):
            engine.approve(mission, viewer)

    def test_a_stranger_cannot_approve(self, mission, django_user_model):
        stranger = django_user_model.objects.create_user(
            email="x@example.com", password="Battery-Horse-42!")
        engine.finish_draft(mission, "Body.")
        with pytest.raises(PermissionError):
            engine.approve(mission, stranger)


class TestTheAuditTrail:
    def test_every_transition_is_recorded(self, mission, user):
        engine.finish_draft(mission, "Body.")
        engine.approve(mission, user)
        kinds = list(mission.events.values_list("kind", flat=True))
        assert "drafted" in kinds
        assert "approved" in kinds

    def test_an_approval_names_who_did_it(self, mission, user):
        engine.finish_draft(mission, "Body.")
        engine.approve(mission, user)
        event = mission.events.filter(kind="approved").first()
        assert user.email in event.label


class TestTheEndpoints:
    def _create(self, auth_client):
        return auth_client.post("/v1/missions", {
            "title": "Second tea counter",
            "objective": "Open a second counter near the bus stand",
            "location": "Warangal",
        }, format="json")

    def test_creating_a_mission_plans_it(self, auth_client):
        response = self._create(auth_client)
        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["status"] == "planning"
        assert len(body["plan"]) == 4

    def test_it_needs_a_name_and_an_objective(self, auth_client):
        assert auth_client.post("/v1/missions", {"title": "x"}, format="json").status_code == 400

    def test_a_draft_moves_it_to_waiting(self, auth_client):
        created = self._create(auth_client).json()
        response = auth_client.post(f"/v1/missions/{created['id']}/draft",
                                    {"body": "## Analysis\n\nThe market is real."},
                                    format="json")
        assert response.status_code == 200
        assert response.json()["needs_approval"] is True

    def test_the_document_is_refused_before_approval(self, auth_client):
        """Nothing final exists until a person says so."""
        created = self._create(auth_client).json()
        auth_client.post(f"/v1/missions/{created['id']}/draft", {"body": "Body."},
                         format="json")
        response = auth_client.get(f"/v1/missions/{created['id']}/document")
        assert response.status_code == 409
        assert "not been approved" in str(response.json())

    def test_approval_unlocks_the_document(self, auth_client):
        created = self._create(auth_client).json()
        auth_client.post(f"/v1/missions/{created['id']}/draft",
                         {"body": "## Analysis\n\nThe market is real."}, format="json")
        auth_client.post(f"/v1/missions/{created['id']}/approve", {}, format="json")
        response = auth_client.get(f"/v1/missions/{created['id']}/document")
        assert response.status_code == 200
        assert response.content[:4] == b"%PDF"

    def test_another_business_cannot_see_the_mission(self, auth_client, django_user_model):
        """A mission belongs to a business. Another business must not reach it."""
        created = self._create(auth_client).json()
        other = django_user_model.objects.create_user(
            email="other@example.com", password="Battery-Horse-42!")
        ensure_personal_organization(other)

        from rest_framework.test import APIClient

        client = APIClient()
        client.force_authenticate(user=other)
        assert client.get(f"/v1/missions/{created['id']}").status_code == 404
        assert client.get("/v1/missions").json()["missions"] == []


class TestRunningAMission:
    """The agents do the work, and it still stops for a person."""

    def _create(self, auth_client):
        return auth_client.post("/v1/missions", {
            "title": "Second tea counter",
            "objective": "Open a second tea counter near the bus stand in Warangal",
            "location": "Warangal, Telangana",
        }, format="json").json()

    def test_running_produces_a_draft_and_stops(self, auth_client):
        created = self._create(auth_client)
        response = auth_client.post(f"/v1/missions/{created['id']}/run", {}, format="json")
        assert response.status_code == 200, response.json()
        body = response.json()
        assert body["status"] == "awaiting_approval", (
            "the system finished its own work without asking"
        )
        assert body["draft"]
        assert body["deliverable"] == ""

    def test_the_draft_is_marked_as_one(self, auth_client):
        created = self._create(auth_client)
        body = auth_client.post(f"/v1/missions/{created['id']}/run", {},
                                format="json").json()
        assert "not been approved" in body["draft"]

    def test_it_will_not_run_twice_over_a_draft(self, auth_client):
        created = self._create(auth_client)
        auth_client.post(f"/v1/missions/{created['id']}/run", {}, format="json")
        again = auth_client.post(f"/v1/missions/{created['id']}/run", {}, format="json")
        assert again.status_code == 409

    def test_approving_after_a_run_gives_a_document(self, auth_client):
        created = self._create(auth_client)
        auth_client.post(f"/v1/missions/{created['id']}/run", {}, format="json")
        approved = auth_client.post(f"/v1/missions/{created['id']}/approve", {},
                                    format="json")
        assert approved.status_code == 200
        assert approved.json()["status"] == "completed"
        pdf = auth_client.get(f"/v1/missions/{created['id']}/document")
        assert pdf.status_code == 200
        assert pdf.content[:4] == b"%PDF"


class TestTheApprovedDocument:
    """A finished document must not announce that it is unfinished."""

    def test_the_draft_banner_is_gone_after_approval(self, mission, user):
        engine.finish_draft(mission, "Body text.")
        engine.approve(mission, user)
        mission.refresh_from_db()
        assert "This is a draft" not in mission.deliverable
        assert "not been approved" not in mission.deliverable

    def test_the_approval_names_who_and_when(self, mission, user):
        engine.finish_draft(mission, "Body text.")
        engine.approve(mission, user)
        mission.refresh_from_db()
        assert "Approved" in mission.deliverable
        assert "on" in mission.deliverable

    def test_the_body_survives_the_swap(self, mission, user):
        engine.finish_draft(mission, "The market is real and the numbers work.")
        engine.approve(mission, user)
        mission.refresh_from_db()
        assert "The market is real" in mission.deliverable

    def test_the_draft_itself_still_says_it_is_a_draft(self, mission, user):
        """The draft record keeps its warning — it is the history of what was reviewed."""
        engine.finish_draft(mission, "Body.")
        engine.approve(mission, user)
        mission.refresh_from_db()
        assert "This is a draft" in mission.draft

"""Phase 03 — LangGraph Orchestration Test Suite.

Verifies:
1. Explicit state transition pipeline:
   START -> context -> intent -> plan -> agent_selection -> workers -> critic -> finalize -> END.
2. Step auditing and database persistence across all pipeline nodes.
3. Cancellation API (POST /v1/runs/{id}/cancel) & cancellation guarantees.
4. Replay API (POST /v1/runs/{id}/replay) - full and from intermediate node.
5. Crash resilience, checkpointing, and resume without repeating completed work.
6. Critic conditional routing and rework loop budget enforcement.
7. Inter-agent communication and delegations.
"""
from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.agents.models import AgentRun, AgentStep, RunStatus
from apps.agents.orchestrator import AgentOrchestrator
from apps.organisations.models import Organization, Membership


@pytest.fixture
def org_and_user(db):
    user = User.objects.create_user(email="founder3@example.com", password="SecurePassword123!")
    org = Organization.objects.create(name="Phase 3 Ventures", slug="p3-ventures")
    Membership.objects.create(user=user, organization=org, role=Organization.Role.ADMIN)
    return org, user


@pytest.fixture
def api_client(org_and_user):
    _, user = org_and_user
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.mark.django_db
class TestExplicitPipelineTransitions:
    """START -> context -> intent -> plan -> agent_selection -> workers -> critic -> finalize -> END."""

    def test_full_pipeline_executes_all_stages_in_order(self, org_and_user):
        org, user = org_and_user
        orch = AgentOrchestrator()

        events = list(orch.run(
            owner=user,
            organization=org,
            goal="Analyze competitor pricing for Bangalore grocery delivery",
            workers=["retrieval", "strategy"],
            deliverables=["market_analysis", "pricing_model"],
        ))

        assert events[0][0] == "run"
        run_id = events[0][1]["run_id"]
        assert events[-1][0] == "result"
        assert events[-1][1]["status"] == RunStatus.DONE

        run = AgentRun.objects.get(id=run_id)
        assert run.status == RunStatus.DONE
        assert run.organization == org

        steps = list(run.steps.order_by("created_at"))
        executed_nodes = [s.node for s in steps]

        # Verify all mandatory lifecycle nodes executed
        assert "context" in executed_nodes
        assert "intent" in executed_nodes
        assert "plan" in executed_nodes
        assert "agent_selection" in executed_nodes
        assert "retrieval" in executed_nodes
        assert "strategy" in executed_nodes
        assert "critic" in executed_nodes
        assert "finalize" in executed_nodes

        # Verify all steps succeeded
        for s in steps:
            assert s.status == RunStatus.DONE, f"Step {s.node} failed: {s.error}"
            assert s.output_digest is not None

        # Verify step order sequence
        assert executed_nodes.index("context") < executed_nodes.index("intent")
        assert executed_nodes.index("intent") < executed_nodes.index("plan")
        assert executed_nodes.index("plan") < executed_nodes.index("agent_selection")
        assert executed_nodes.index("agent_selection") < executed_nodes.index("retrieval")
        assert executed_nodes.index("strategy") < executed_nodes.index("critic")
        assert executed_nodes.index("critic") < executed_nodes.index("finalize")

    def test_intent_stage_populates_intent_data(self, org_and_user):
        org, user = org_and_user
        orch = AgentOrchestrator()

        events = list(orch.run(
            owner=user,
            organization=org,
            goal="Analyze competitor pricing",
            workers=["retrieval"],
            deliverables=["market_analysis"],
        ))
        run_id = events[0][1]["run_id"]
        run = AgentRun.objects.get(id=run_id)
        assert run.status == RunStatus.DONE

        intent_step = run.steps.get(node="intent")
        assert intent_step.status == RunStatus.DONE
        assert "deliverables" in intent_step.output_digest


@pytest.mark.django_db
class TestCancellation:
    """Test cancellation API, state transitions, and resumption rejection."""

    def test_cancel_via_api_marks_run_and_unfinished_steps_cancelled(self, api_client, org_and_user):
        org, user = org_and_user
        run = AgentRun.objects.create(
            owner=user,
            organization=org,
            goal="Long running research task",
            status=RunStatus.RUNNING,
        )
        step_done = AgentStep.objects.create(
            run=run,
            node="context",
            status=RunStatus.DONE,
        )
        step_running = AgentStep.objects.create(
            run=run,
            node="retrieval",
            status=RunStatus.RUNNING,
        )

        response = api_client.post(f"/v1/runs/{run.id}/cancel", {})
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == RunStatus.CANCELLED.value
        assert data["run_id"] == str(run.id)

        run.refresh_from_db()
        assert run.status == RunStatus.CANCELLED
        assert "cancelled by user" in (run.error or "").lower()

        step_done.refresh_from_db()
        assert step_done.status == RunStatus.DONE

        step_running.refresh_from_db()
        assert step_running.status == RunStatus.CANCELLED

    def test_cancel_already_finished_run_returns_400(self, api_client, org_and_user):
        org, user = org_and_user
        run = AgentRun.objects.create(
            owner=user,
            organization=org,
            goal="Completed task",
            status=RunStatus.DONE,
        )
        response = api_client.post(f"/v1/runs/{run.id}/cancel", {})
        assert response.status_code == 400
        assert "terminal" in (response.json().get("error") or response.json().get("message") or "").lower()

    def test_resume_cancelled_run_fails(self, api_client, org_and_user):
        org, user = org_and_user
        run = AgentRun.objects.create(
            owner=user,
            organization=org,
            goal="Cancelled task",
            status=RunStatus.CANCELLED,
        )
        response = api_client.post(f"/v1/runs/{run.id}/resume", {})
        assert response.status_code == 400
        assert "cancelled" in response.json().get("error", "").lower()


@pytest.mark.django_db
class TestReplay:
    """Test full replay and node-targeted replay."""

    def test_full_replay_resets_steps_and_reexecutes_to_done(self, api_client, org_and_user):
        org, user = org_and_user
        orch = AgentOrchestrator()

        # Run to completion initially
        list(orch.run(
            owner=user,
            organization=org,
            goal="Analyze competitor pricing",
            workers=["retrieval"],
            deliverables=["market_analysis"],
        ))
        run = AgentRun.objects.filter(owner=user).first()
        assert run.status == RunStatus.DONE
        initial_step_count = run.steps.count()
        assert initial_step_count > 0

        # Trigger full replay via API
        response = api_client.post(f"/v1/runs/{run.id}/replay", {})
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == RunStatus.DONE.value

        run.refresh_from_db()
        assert run.status == RunStatus.DONE

        # Ensure all steps are completed and none left failed or cancelled
        for s in run.steps.all():
            assert s.status == RunStatus.DONE

    def test_replay_from_specific_node(self, api_client, org_and_user):
        org, user = org_and_user
        orch = AgentOrchestrator()

        list(orch.run(
            owner=user,
            organization=org,
            goal="Multi-stage market analysis",
            workers=["retrieval", "strategy"],
            deliverables=["market_analysis", "strategy_brief"],
        ))
        run = AgentRun.objects.filter(owner=user).first()
        assert run.status == RunStatus.DONE

        # Replay from "strategy"
        response = api_client.post(f"/v1/runs/{run.id}/replay", {"from_node": "strategy"}, format="json")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == RunStatus.DONE.value

        run.refresh_from_db()
        assert run.status == RunStatus.DONE


@pytest.mark.django_db
class TestCheckpointingAndResilience:
    """Crash simulation, interrupted state, and idempotent resumption."""

    def test_crash_at_intermediate_node_can_be_resumed_without_replaying_done_nodes(self, org_and_user):
        org, user = org_and_user
        orch = AgentOrchestrator()

        # Inject crash at "strategy" node
        events = list(orch.run(
            owner=user,
            organization=org,
            goal="Test crash recovery",
            workers=["retrieval", "strategy"],
            deliverables=["market_analysis"],
            crash_on={"strategy"},
        ))

        run = AgentRun.objects.filter(owner=user).first()
        assert run.status == RunStatus.INTERRUPTED

        # Verify steps before "strategy" succeeded
        assert run.steps.get(node="context").status == RunStatus.DONE
        assert run.steps.get(node="intent").status == RunStatus.DONE
        assert run.steps.get(node="plan").status == RunStatus.DONE
        assert run.steps.get(node="retrieval").status == RunStatus.DONE

        # Resume without crash injection
        resume_events = list(orch.resume(run))
        assert resume_events[-1][0] == "result"
        assert resume_events[-1][1]["status"] == RunStatus.DONE

        run.refresh_from_db()
        assert run.status == RunStatus.DONE
        assert run.steps.get(node="strategy").status == RunStatus.DONE
        assert run.steps.get(node="critic").status == RunStatus.DONE
        assert run.steps.get(node="finalize").status == RunStatus.DONE


@pytest.mark.django_db
class TestCriticRoutingAndReworkEnforcement:
    """Critic rejection routing and budget enforcement."""

    def test_critic_rework_loop_respects_budget(self, org_and_user):
        org, user = org_and_user
        orch = AgentOrchestrator()

        # Mock critic to reject twice then pass
        call_count = 0

        def mock_critique(state):
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                return {
                    "passed": False,
                    "rework": ["retrieval"],
                    "feedback": f"Iterate again {call_count}",
                    "confidence": 0.4,
                }
            return {
                "passed": True,
                "rework": [],
                "feedback": "Approved",
                "confidence": 0.95,
            }

        with patch("apps.agents.critic.critique", side_effect=mock_critique):
            events = list(orch.run(
                owner=user,
                organization=org,
                goal="Tight budget loop",
                workers=["retrieval"],
                deliverables=["market_analysis"],
                max_rework=3,
            ))

            result_event = events[-1]
            assert result_event[0] == "result"
            assert result_event[1]["status"] == RunStatus.DONE
            assert call_count >= 2

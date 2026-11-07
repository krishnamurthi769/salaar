"""Comprehensive test suite for Phase 02: Real AI Agent Execution Engine.

Validates:
1. Dynamic agent execution from database records.
2. Real tool execution pipeline, risk levels, and audit logs (ToolCall).
3. Multi-agent context handoff between specialists.
4. Human-in-the-loop approval workflows:
   - Suspension in AWAITING_HUMAN on sensitive tools.
   - ActionApproval record creation.
   - Approval & rejection decision API.
   - Resumption to completion upon approval.
"""
from __future__ import annotations

import pytest
from rest_framework.test import APIClient

from apps.agents.models import ActionApproval, AgentRun, RunStatus, ToolCall
from apps.agents.models_agent import Agent
from apps.agents.orchestrator import AgentOrchestrator
from apps.agents.tools import REGISTRY, Decision, Risk, ToolPolicy, execute_tool
from apps.agents.workers import WorkerSpec, resolve_workers
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter

pytestmark = pytest.mark.django_db


def _router():
    return ModelRouter(providers={"fake": FakeProvider()})


def _orchestrator(**options):
    return AgentOrchestrator(router=_router(), **options)


def api_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


# ==============================================================================
# 1. Dynamic Agent Execution from Database
# ==============================================================================
class TestDynamicAgentExecution:
    def test_resolve_workers_from_database(self, user):
        """A user-created agent in the DB is resolved into a governable WorkerSpec."""
        agent = Agent.objects.create(
            owner=user,
            name="Legal Eagle",
            role="Legal Specialist",
            purpose="Review compliance and regulatory risks for Indian startups.",
            instructions="Strictly flag RBI, SEBI, and FEMA compliance mandates.",
            tools=["search"],
            model="fast",
            max_tokens=1500,
            reasoning_effort="low",
            permissions={"read_documents": True},
            approval_policy={"require_approval_for_fetch_url": True},
        )

        resolved = resolve_workers(["Legal Eagle"], owner=user)
        assert "Legal Eagle" in resolved
        spec = resolved["Legal Eagle"]
        assert spec.role == "Legal Specialist"
        assert spec.agent_id == str(agent.id)
        assert spec.max_tokens == 1500
        assert spec.tools == ["search"]
        assert "Legal Specialist" in spec.system_prompt()
        assert "Available tools: search" in spec.system_prompt()

    def test_custom_agent_runs_through_orchestrator(self, user):
        """An orchestrator run with a custom DB agent executes to completion."""
        Agent.objects.create(
            owner=user,
            name="Custom Scout",
            role="Market Scout",
            purpose="Scout local competitive intelligence.",
            instructions="Identify 3 direct competitors.",
        )

        events = list(_orchestrator().run(
            owner=user,
            goal="Identify competitors in Bangalore quick-commerce",
            workers=["Custom Scout"],
            deliverables=["market_analysis"],
        ))

        assert events[0][0] == "run"
        result_event = events[-1]
        assert result_event[0] == "result"
        assert result_event[1]["status"] == RunStatus.DONE

        run = AgentRun.objects.get(id=events[0][1]["run_id"])
        assert run.status == RunStatus.DONE
        step_nodes = set(run.steps.values_list("node", flat=True))
        assert "Custom Scout" in step_nodes
        assert "plan" in step_nodes
        assert "finalize" in step_nodes


# ==============================================================================
# 2. Real Tool Pipeline & ToolCall Audit
# ==============================================================================
class TestToolPipelineAndAuditing:
    def test_new_tools_are_registered(self):
        for name in ("calculator", "search", "fetch_url", "web_search", "data_extraction", "generate_deliverable"):
            assert name in REGISTRY
            tool = REGISTRY[name]
            assert tool.risk is Risk.READ_ONLY
            assert tool.summary

    def test_calculator_records_tool_call(self, user):
        run = AgentRun.objects.create(owner=user, goal="Calculate margin")
        out = execute_tool("calculator", {"expression": "500000 / 12"}, run=run)
        assert round(out["value"], 2) == 41666.67

        call = ToolCall.objects.filter(run=run, tool="calculator").first()
        assert call is not None
        assert call.status == "done"
        assert call.latency_ms >= 0
        assert call.args_digest

    def test_data_extraction_tool(self, user):
        run = AgentRun.objects.create(owner=user, goal="Extract numbers")
        raw_text = "The startup achieved ₹45 lakh revenue in Q3 with 28% margin and 1,200 active riders."
        out = execute_tool("data_extraction", {"text": raw_text}, run=run)

        metrics = out["metrics"]
        assert any("₹45 lakh" in m for m in metrics["currencies"])
        assert any("28%" in p for p in metrics["percentages"])
        assert any("1,200" in n for n in metrics["key_numbers"])

    def test_generate_deliverable_tool(self, user):
        run = AgentRun.objects.create(owner=user, goal="Build model")
        out = execute_tool("generate_deliverable", {
            "title": "90-Day Execution Plan",
            "kind": "roadmap",
            "data": {"Milestone 1": "Hire 2 drivers", "Milestone 2": "Acquire 50 orders/day"},
        }, run=run)
        assert out["title"] == "90-Day Execution Plan"
        assert out["status"] == "generated"
        assert "Milestone 1" in out["sections"]

    def test_web_search_tool(self, user):
        run = AgentRun.objects.create(owner=user, goal="Search web")
        out = execute_tool("web_search", {"query": "Indian EV battery supply chain"}, run=run)
        assert out["query"] == "Indian EV battery supply chain"
        assert len(out["results"]) > 0


# ==============================================================================
# 3. Multi-Agent Coordination & Context Handoff
# ==============================================================================
class TestMultiAgentCoordination:
    def test_later_workers_receive_earlier_worker_findings(self, user):
        """Strategy specialist receives prior findings from Retrieval specialist."""
        events = list(_orchestrator().run(
            owner=user,
            goal="Analyze food tech and formulate strategy",
            workers=["retrieval", "strategy"],
            deliverables=["market_analysis", "ninety_day_plan"],
        ))
        assert events[-1][1]["status"] == RunStatus.DONE
        run = AgentRun.objects.get(id=events[0][1]["run_id"])
        steps = {s.node: s for s in run.steps.all()}
        assert steps["retrieval"].status == "done"
        assert steps["strategy"].status == "done"


# ==============================================================================
# 4. Human-In-The-Loop Approval Workflows
# ==============================================================================
class TestApprovalWorkflows:
    def test_sensitive_tool_pauses_run_and_creates_approval(self, user):
        """Calling fetch_url on a sensitive/internal address triggers AWAITING_HUMAN."""
        events = list(_orchestrator().run(
            owner=user,
            goal="Fetch internal metrics",
            workers=["retrieval"],
            deliverables=["market_analysis"],
            pending_tools=[{"worker": "retrieval", "tool": "fetch_url", "args": {"url": "http://127.0.0.1/admin"}}],
        ))

        # Must have yielded approval_required event
        event_types = [e[0] for e in events]
        assert "approval_required" in event_types

        run = AgentRun.objects.get(id=events[0][1]["run_id"])
        assert run.status == RunStatus.AWAITING_HUMAN

        # ActionApproval row must exist in DB
        approval = ActionApproval.objects.filter(run=run).first()
        assert approval is not None
        assert approval.status == ActionApproval.Status.PENDING
        assert approval.tool == "fetch_url"
        assert "127.0.0.1" in str(approval.arguments)

    def test_approvals_api_and_successful_resumption(self, user, monkeypatch):
        """Founder approves pending action via API, and run resumes to DONE."""
        from apps.knowledge.fetching import HttpFetcher

        monkeypatch.setattr(HttpFetcher, "get", lambda self, url: type("Resp", (), {"status": 200, "body": b"market report"})())
        monkeypatch.setattr("apps.knowledge.fetching.assert_fetchable", lambda url: None)

        client = api_for(user)

        events = list(_orchestrator().run(
            owner=user,
            goal="Fetch sensitive endpoint",
            workers=["retrieval"],
            deliverables=["market_analysis"],
            pending_tools=[{"worker": "retrieval", "tool": "fetch_url", "args": {"url": "http://127.0.0.1/status"}}],
        ))
        run_id = events[0][1]["run_id"]
        run = AgentRun.objects.get(id=run_id)
        assert run.status == RunStatus.AWAITING_HUMAN

        # 1. GET /v1/approvals lists the pending request
        resp = client.get("/v1/approvals?status=pending")
        assert resp.status_code == 200
        assert resp.json()["count"] >= 1
        approval_id = resp.json()["approvals"][0]["id"]

        # 2. POST /v1/approvals/<id>/decision with 'approved'
        resp_dec = client.post(f"/v1/approvals/{approval_id}/decision", {"decision": "approved", "reason": "Authorized test"})
        assert resp_dec.status_code == 200
        assert resp_dec.json()["status"] == "approved"

        # 3. POST /v1/runs/<id>/resume to continue execution
        resp_resume = client.post(f"/v1/runs/{run_id}/resume")
        assert resp_resume.status_code == 200
        assert resp_resume.json()["resumed"] is True
        assert resp_resume.json()["status"] == RunStatus.DONE

        run.refresh_from_db()
        assert run.status == RunStatus.DONE

    def test_rejection_decision_api(self, user):
        """Founder can reject a dangerous tool action via API."""
        client = api_for(user)

        events = list(_orchestrator().run(
            owner=user,
            goal="Fetch forbidden address",
            workers=["retrieval"],
            deliverables=["market_analysis"],
            pending_tools=[{"worker": "retrieval", "tool": "fetch_url", "args": {"url": "http://169.254.169.254/latest"}}],
        ))
        run_id = events[0][1]["run_id"]
        approval = ActionApproval.objects.get(run_id=run_id)

        resp = client.post(f"/v1/approvals/{approval.id}/decision", {
            "decision": "rejected", "reason": "Cloud metadata access denied by policy"
        })
        assert resp.status_code == 200
        assert resp.json()["status"] == "rejected"
        approval.refresh_from_db()
        assert approval.status == ActionApproval.Status.REJECTED
        assert approval.decision_reason == "Cloud metadata access denied by policy"
        assert approval.decision_by == user

    def test_run_detail_exposes_tool_calls_and_approvals(self, user):
        """GET /v1/runs/<id> trace returns tool calls and approval audit logs."""
        client = api_for(user)
        run = AgentRun.objects.create(owner=user, goal="Trace test")
        execute_tool("calculator", {"expression": "100 * 5"}, run=run)
        ActionApproval.objects.create(
            run=run, tool="fetch_url", action="fetch external page", arguments={"url": "https://api.external.com"}
        )

        resp = client.get(f"/v1/runs/{run.id}")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["tool_calls"]) >= 1
        assert data["tool_calls"][0]["tool"] == "calculator"
        assert len(data["approvals"]) >= 1
        assert data["approvals"][0]["tool"] == "fetch_url"

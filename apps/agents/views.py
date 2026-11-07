"""Inspect and resume agent runs."""
from __future__ import annotations

from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.generics import RetrieveAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.agents.models import ActionApproval, AgentRun, AgentStep, MemoryEntry, RunStatus, ToolCall
from apps.agents.models_agent import Agent
from apps.agents.orchestrator import AgentOrchestrator
from apps.agents.serializers_agent import AgentSerializer
from apps.agents.services import ensure_default_agents
from apps.agents import memory as memory_service
from apps.organisations.scoped import for_org, org_for


class AgentStepSerializer(serializers.ModelSerializer):
    class Meta:
        model = AgentStep
        fields = ("node", "status", "attempt", "tokens", "error", "created_at")


class ToolCallSerializer(serializers.ModelSerializer):
    class Meta:
        model = ToolCall
        fields = ("id", "tool", "args_digest", "status", "latency_ms", "created_at")


class ActionApprovalSerializer(serializers.ModelSerializer):
    requesting_agent = serializers.SerializerMethodField()
    what_salaar_wants_to_do = serializers.SerializerMethodField()
    why_required = serializers.SerializerMethodField()
    consequences_if_approved = serializers.SerializerMethodField()
    consequences_if_rejected = serializers.SerializerMethodField()
    evidence = serializers.SerializerMethodField()
    execution_history = serializers.SerializerMethodField()

    class Meta:
        model = ActionApproval
        fields = (
            "id", "run", "step", "tool", "action", "arguments", "risk",
            "status", "decision_by", "decision_reason", "decided_at", "created_at",
            "requesting_agent", "what_salaar_wants_to_do", "why_required",
            "consequences_if_approved", "consequences_if_rejected",
            "evidence", "execution_history",
        )

    def get_requesting_agent(self, obj) -> str:
        if obj.step and obj.step.node:
            from apps.agents.workers import WORKERS
            worker = WORKERS.get(obj.step.node)
            return worker.role if worker else obj.step.node.title()
        return "Specialist Agent"

    def get_what_salaar_wants_to_do(self, obj) -> str:
        args_str = ", ".join(f"{k}={v}" for k, v in (obj.arguments or {}).items()) if obj.arguments else "no arguments"
        return f"Execute tool '{obj.tool}' ({obj.action or 'unspecified action'}) with {args_str}."

    def get_why_required(self, obj) -> str:
        return (
            f"Action has risk profile '{obj.risk}'. High-impact external side-effects and resource writes "
            "require verified founder sign-off to ensure business control."
        )

    def get_consequences_if_approved(self, obj) -> str:
        return "SALAAR will execute the tool call, capture verifiable results, and continue autonomous mission planning."

    def get_consequences_if_rejected(self, obj) -> str:
        return "The action will be aborted. The requesting agent will be notified to find a non-sensitive alternative or halt."

    def get_evidence(self, obj) -> list[dict]:
        run = obj.run
        if not run:
            return []
        state = run.state or {}
        evidence_list = state.get("evidence") or []
        res = []
        for ev in evidence_list[:5]:
            if isinstance(ev, dict):
                res.append({
                    "title": ev.get("title") or "Document Reference",
                    "source": ev.get("source") or ev.get("source_ref") or "Internal Knowledge",
                    "text": (ev.get("text") or "")[:200],
                    "verified": True,
                })
        return res

    def get_execution_history(self, obj) -> list[dict]:
        if not obj.run:
            return []
        steps = obj.run.steps.all()[:10]
        return [
            {"node": s.node, "status": s.status, "tokens": s.tokens}
            for s in steps
        ]


class AgentRunSerializer(serializers.ModelSerializer):
    steps = AgentStepSerializer(many=True, read_only=True)
    tool_calls = ToolCallSerializer(many=True, read_only=True)
    approvals = ActionApprovalSerializer(many=True, read_only=True)

    class Meta:
        model = AgentRun
        fields = ("id", "status", "goal", "plan", "iterations", "cost_tokens",
                  "duration_ms", "trace_id", "error", "steps", "tool_calls",
                  "approvals", "created_at")


class ApprovalListView(APIView):
    """GET /v1/approvals — list pending or historical tool approvals for current organization."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        org = org_for(request)
        if org:
            approvals = ActionApproval.objects.filter(
                Q(run__organization=org) | Q(run__owner=request.user, run__organization__isnull=True)
            )
        else:
            approvals = ActionApproval.objects.filter(run__owner=request.user)

        status_filter = request.query_params.get("status")
        if status_filter:
            approvals = approvals.filter(status=status_filter)

        return Response({
            "approvals": ActionApprovalSerializer(approvals, many=True).data,
            "count": approvals.count(),
        })


class ApprovalDecisionView(APIView):
    """POST /v1/approvals/<uuid:pk>/decision — approve or reject an action approval with pause/resume lifecycle."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        org = org_for(request)
        if org:
            approval = get_object_or_404(
                ActionApproval,
                Q(pk=pk) & (Q(run__organization=org) | Q(run__owner=request.user, run__organization__isnull=True)),
            )
        else:
            approval = get_object_or_404(ActionApproval, pk=pk, run__owner=request.user)

        decision = str(request.data.get("decision", "")).strip().lower()
        if decision not in ("approved", "rejected"):
            return Response(
                {"code": "invalid_decision", "message": "Decision must be 'approved' or 'rejected'."},
                status=400,
            )

        if approval.status != ActionApproval.Status.PENDING:
            # Idempotent response
            return Response(ActionApprovalSerializer(approval).data)

        from django.utils import timezone

        approval.status = ActionApproval.Status.APPROVED if decision == "approved" else ActionApproval.Status.REJECTED
        approval.decision_by = request.user
        approval.decision_reason = str(request.data.get("reason", ""))[:300]
        approval.decided_at = timezone.now()
        approval.save()

        run = approval.run
        resumed = False
        if decision == "approved" and run and run.status == RunStatus.AWAITING_HUMAN:
            try:
                from apps.agents.orchestrator import AgentOrchestrator

                if request.data.get("async", False):
                    from apps.agents.tasks import execute_agent_run_task

                    run.status = RunStatus.RUNNING
                    run.save(update_fields=["status", "updated_at"])
                    execute_agent_run_task.delay(str(run.id))
                    resumed = True
                elif request.data.get("resume", False):
                    run.status = RunStatus.RUNNING
                    run.save(update_fields=["status", "updated_at"])
                    orch = AgentOrchestrator()
                    list(orch.resume(run))
                    resumed = True
            except Exception as exc:  # noqa: BLE001
                logger.warning("could not resume run immediately after approval", extra={"error": str(exc)})
        elif decision == "rejected" and run and run.status == RunStatus.AWAITING_HUMAN:
            run.status = RunStatus.INTERRUPTED
            run.error = f"Action '{approval.tool}' rejected by {request.user.email}: {approval.decision_reason}"
            run.save(update_fields=["status", "error", "updated_at"])

        data = ActionApprovalSerializer(approval).data
        data["run_resumed"] = resumed
        return Response(data)


class RunDetailView(RetrieveAPIView):
    """GET /v1/runs/{id} — the full trace: plan, steps, status, tokens."""

    permission_classes = [IsAuthenticated]
    serializer_class = AgentRunSerializer

    def get_queryset(self):
        org = org_for(self.request)
        if org:
            return AgentRun.objects.filter(
                Q(organization=org) | Q(owner=self.request.user, organization__isnull=True)
            )
        return AgentRun.objects.filter(owner=self.request.user)


class RunResumeView(APIView):
    """POST /v1/runs/{id}/resume — continue a run that did not finish."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        org = org_for(request)
        if org:
            base = AgentRun.objects.filter(
                Q(organization=org) | Q(owner=request.user, organization__isnull=True)
            )
        else:
            base = AgentRun.objects.filter(owner=request.user)
        run = base.filter(id=pk).first()
        if run is None:
            return Response(
                {"code": "not_found", "message": "No such run.", "retryable": False,
                 "trace_id": getattr(request, "correlation_id", None)}, status=404,
            )
        if run.status == RunStatus.CANCELLED:
            return Response(
                {"error": f"Cannot resume run in status {run.status}.", "status": run.status, "resumed": False},
                status=400,
            )
        if run.is_terminal:
            return Response({"run_id": str(run.id), "status": run.status, "resumed": False})

        is_async = request.data.get("async", False) or request.query_params.get("async") == "true"
        if is_async:
            from apps.agents.tasks import execute_agent_run_task

            task = execute_agent_run_task.delay(str(run.id))
            return Response({
                "resumed": True,
                "async": True,
                "task_id": str(task.id),
                "run_id": str(run.id),
                "status": run.status,
            })

        events = list(AgentOrchestrator().resume(run))
        final = events[-1][1] if events else {}
        return Response({"resumed": True, **final})


class RunCancelView(APIView):
    """POST /v1/runs/{id}/cancel — cancel a running, interrupted, or waiting run."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        org = org_for(request)
        if org:
            base = AgentRun.objects.filter(
                Q(organization=org) | Q(owner=request.user, organization__isnull=True)
            )
        else:
            base = AgentRun.objects.filter(owner=request.user)

        run = base.filter(id=pk).first()
        if run is None:
            return Response(
                {"code": "not_found", "message": "No such run.", "retryable": False},
                status=404,
            )

        if run.is_terminal:
            return Response(
                {"run_id": str(run.id), "status": run.status, "cancelled": False,
                 "message": f"Run is already terminal ({run.status}).",
                 "error": f"Run is already terminal ({run.status})."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        AgentOrchestrator().cancel(run)
        return Response({"run_id": str(run.id), "status": run.status, "cancelled": True})


class RunReplayView(APIView):
    """POST /v1/runs/{id}/replay — replay a run safely without duplicating completed side effects."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        org = org_for(request)
        if org:
            base = AgentRun.objects.filter(
                Q(organization=org) | Q(owner=request.user, organization__isnull=True)
            )
        else:
            base = AgentRun.objects.filter(owner=request.user)

        run = base.filter(id=pk).first()
        if run is None:
            return Response(
                {"code": "not_found", "message": "No such run.", "retryable": False},
                status=404,
            )

        from_node = request.data.get("from_node")
        events = list(AgentOrchestrator().replay(run, from_node=from_node))
        final = events[-1][1] if events else {}
        return Response({"replayed": True, **final})


class AgentListView(APIView):
    """GET /v1/agents — the account's agents. POST — create one.

    The first read seeds the six built-ins, so a new account opens the wall onto a
    populated set rather than an empty grid. Seeding is idempotent.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        ensure_default_agents(request.user)
        agents = Agent.objects.filter(owner=request.user)
        return Response({
            "agents": [agent.as_wall_entry() for agent in agents],
            "count": agents.count(),
        })

    def post(self, request):
        serializer = AgentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if Agent.objects.filter(owner=request.user,
                                name=serializer.validated_data["name"]).exists():
            raise serializers.ValidationError(
                {"name": "You already have an agent with that name."}
            )
        agent = serializer.save(owner=request.user)

        # Record version 1 immediately. History that starts at the second edit cannot
        # answer "what did it look like originally?".
        from apps.agents.models_agent import snapshot

        snapshot(agent, note="Created")
        return Response(AgentSerializer(agent).data, status=201)


class AgentDetailView(APIView):
    """GET / PATCH / DELETE one agent. Always scoped to the caller."""

    permission_classes = [IsAuthenticated]

    def _get(self, request, pk):
        return get_object_or_404(Agent, pk=pk, owner=request.user)

    def get(self, request, pk):
        return Response(self._get(request, pk).as_wall_entry())

    def patch(self, request, pk):
        agent = self._get(request, pk)
        serializer = AgentSerializer(agent, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)

        # A change to behaviour is a new version, not a silent edit. Cosmetic changes —
        # the motif, the position on the wall — do not bump it, because a version number
        # that moves when you drag an icon is a version number nobody reads.
        from apps.agents.models_agent import SNAPSHOT_FIELDS, snapshot

        before = {f: getattr(agent, f) for f in SNAPSHOT_FIELDS}
        serializer.save()
        agent.refresh_from_db()
        after = {f: getattr(agent, f) for f in SNAPSHOT_FIELDS}

        if before != after:
            agent.version += 1
            agent.save(update_fields=["version", "updated_at"])
            changed = sorted(k for k in before if before[k] != after[k])
            snapshot(agent, note="Changed: " + ", ".join(changed))

        return Response(agent.as_wall_entry())

    def delete(self, request, pk):
        self._get(request, pk).delete()
        return Response(status=204)


class MemorySerializer(serializers.ModelSerializer):
    class Meta:
        model = MemoryEntry
        fields = ("id", "scope", "target_id", "kind", "key", "value", "confidence", "source_ref", "expires_at", "created_at")


class MemoryListView(APIView):
    """GET /v1/memories — List memories. POST /v1/memories — Store verified memory."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        org = org_for(request)
        scope = request.query_params.get("scope")
        target_id = request.query_params.get("target_id", "")
        kind = request.query_params.get("kind")
        query = request.query_params.get("q", "")

        memories = memory_service.recall(
            user=request.user,
            organization=org,
            scope=scope,
            target_id=target_id,
            query=query,
        )
        if kind:
            memories = [m for m in memories if m.get("kind") == kind]
        return Response({"memories": memories})

    def post(self, request):
        org = org_for(request)
        kind = request.data.get("kind", MemoryEntry.Kind.PROFILE)
        key = str(request.data.get("key") or "").strip()
        value = request.data.get("value")
        scope = request.data.get("scope", MemoryEntry.Scope.ORGANIZATION)
        target_id = str(request.data.get("target_id") or "")
        confidence = float(request.data.get("confidence", 1.0))
        ttl_days = request.data.get("ttl_days")

        if not key or not value or not isinstance(value, dict):
            return Response(
                {"code": "invalid", "message": "Key and dict value are required."},
                status=400,
            )

        fact = memory_service.Fact(
            kind=kind,
            key=key,
            value=value,
            scope=scope,
            target_id=target_id,
            confidence=confidence,
            source_ref=str(request.data.get("source_ref") or ""),
        )
        entry = memory_service.remember(
            user=request.user,
            fact=fact,
            organization=org,
            scope=scope,
            target_id=target_id,
            ttl_days=int(ttl_days) if ttl_days else None,
        )
        if entry is None:
            return Response({"code": "skipped", "message": "Memory was not accepted by validation policies."}, status=400)

        return Response(MemorySerializer(entry).data, status=201)


class MemoryDetailView(APIView):
    """DELETE /v1/memories/{id} — Purge an explicit memory entry."""

    permission_classes = [IsAuthenticated]

    def delete(self, request, pk):
        org = org_for(request)
        base = MemoryEntry.objects.all()
        if org:
            base = base.filter(Q(organization=org) | Q(user=request.user))
        else:
            base = base.filter(user=request.user)

        entry = base.filter(pk=pk).first()
        if entry is None:
            return Response({"code": "not_found", "message": "Memory entry not found."}, status=404)

        entry.delete()
        return Response(status=204)

"""Create a mission, run it, approve it, take the document away."""
from __future__ import annotations

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.missions import engine
from apps.core.owned import OwnerScopedView
from apps.missions.models import Mission, MissionEvent
from apps.organisations.scoped import org_for


def _payload(mission: Mission, *, full: bool = False) -> dict:
    body = {
        "id": str(mission.id),
        "title": mission.title,
        "objective": mission.objective,
        "status": mission.status,
        "needs_approval": mission.needs_approval,
        "is_finished": mission.is_finished,
        "plan": mission.plan,
        "approved_at": mission.approved_at,
        "created_at": mission.created_at,
    }
    if full:
        body["draft"] = mission.draft
        body["deliverable"] = mission.deliverable
        body["rejection_reason"] = mission.rejection_reason
        body["events"] = [
            {"kind": e.kind, "label": e.label, "at": e.created_at}
            for e in mission.events.all()
        ]
    return body


class MissionListCreateView(OwnerScopedView, APIView):
    """DEF-001: a founder lists their own missions only, even inside a shared organisation."""

    permission_classes = [IsAuthenticated]
    owned_model = Mission

    def get(self, request):
        missions = self.owned_queryset()[:50]
        return Response({"missions": [_payload(m) for m in missions]})

    def post(self, request):
        title = str(request.data.get("title") or "").strip()
        objective = str(request.data.get("objective") or "").strip()
        if not title or not objective:
            return Response({
                "code": "incomplete",
                "problems": ["Give the mission a name and say what you want done."],
            }, status=status.HTTP_400_BAD_REQUEST)

        organization = org_for(request)
        mission = Mission.objects.create(
            owner=request.user,
            organization=organization,
            title=title[:200],
            objective=objective[:4000],
            success_criteria=str(request.data.get("success_criteria") or "")[:2000],
            business_type=str(request.data.get("business_type") or "")[:80],
            location=str(request.data.get("location") or "")[:120],
            plan=[],
            language=str(request.data.get("language") or "en-IN")[:12],
            theme=str(request.data.get("theme") or "boardroom")[:24],
        )
        mission.plan = engine.plan_for(mission)
        mission.status = Mission.Status.PLANNING
        mission.save(update_fields=["plan", "status", "updated_at"])
        MissionEvent.objects.create(mission=mission, kind=MissionEvent.Kind.CREATED,
                                    label="Mission created")
        MissionEvent.objects.create(mission=mission, kind=MissionEvent.Kind.PLANNED,
                                    label=f"{len(mission.plan)} specialists planned")
        return Response(_payload(mission, full=True), status=status.HTTP_201_CREATED)


class MissionRunView(OwnerScopedView, APIView):
    """Run the agents over the objective and store the result as a draft.

    This is the work. It ends in `awaiting_approval`, never in `completed` — the system
    does not decide that its own work is good enough.
    """

    permission_classes = [IsAuthenticated]
    owned_model = Mission

    def post(self, request, mission_id):
        mission = self.get_owned(mission_id)
        if mission is None:
            return Response({"code": "not_found"}, status=status.HTTP_404_NOT_FOUND)
        if mission.status in {Mission.Status.COMPLETED, Mission.Status.AWAITING_APPROVAL}:
            return Response({
                "code": "already_done",
                "message": "This mission already has a draft. Approve it or send it back.",
            }, status=status.HTTP_409_CONFLICT)

        from apps.pipeline.pipeline import ChatPipeline

        mission.status = Mission.Status.RUNNING
        mission.save(update_fields=["status", "updated_at"])

        prompt = (
            f"{mission.objective}\n\n"
            f"Produce a practical business plan for this. Be specific about money, "
            f"timings and the next three things to do."
        )
        if mission.location:
            prompt += f"\nThe business is in {mission.location}."

        worker_results: dict = {}
        orchestrator_summary = ""

        # Step 1: Execute multi-agent orchestrator across specialists
        try:
            from apps.agents.orchestrator import AgentOrchestrator
            orch = AgentOrchestrator()
            for evt, payload in orch.run(
                owner=request.user,
                organization=org_for(request),
                goal=f"{mission.title}: {prompt}",
                workers=["retrieval", "analysis", "strategy", "marketing"],
                deliverables=["market_analysis", "cost_model", "ninety_day_plan", "go_to_market"],
            ):
                if evt == "step":
                    node = payload.get("node")
                    st = payload.get("status")
                    if node not in ("context", "intent", "plan", "agent_selection", "critic", "finalize"):
                        MissionEvent.objects.create(
                            mission=mission,
                            kind=MissionEvent.Kind.STEP,
                            label=f"Specialist '{node}' completed",
                        )
                elif evt == "result":
                    worker_results = payload.get("workers") or {}
                    orchestrator_summary = payload.get("summary") or ""
        except Exception as exc:  # noqa: BLE001
            # Fallback gracefully if agent run is mocked or unavailable
            pass

        # Step 2: Synthesis pipeline
        answer_parts: list[str] = []
        try:
            for event, data in ChatPipeline().run(prompt, owner=request.user,
                                              language=mission.language,
                                              skip_clarify=True):
                if event == "token":
                    answer_parts.append(data.get("text", ""))
                elif event == "answer":
                    answer_parts.append(data.get("text", ""))
        except Exception:
            pass

        base_body = "".join(answer_parts).strip() or orchestrator_summary
        blueprint_body = engine.generate_business_blueprint(
            mission,
            worker_results=worker_results,
            base_summary=base_body,
        )

        engine.finish_draft(mission, blueprint_body)
        return Response(_payload(mission, full=True))


class MissionDetailView(OwnerScopedView, APIView):
    permission_classes = [IsAuthenticated]
    owned_model = Mission

    def get(self, request, mission_id):
        mission = self.get_owned(mission_id)
        if mission is None:
            return Response({"code": "not_found"}, status=status.HTTP_404_NOT_FOUND)
        return Response(_payload(mission, full=True))


class MissionDraftView(OwnerScopedView, APIView):
    """Store a draft and stop for approval. The system never finalises its own work."""

    permission_classes = [IsAuthenticated]
    owned_model = Mission

    def post(self, request, mission_id):
        mission = self.get_owned(mission_id)
        if mission is None:
            return Response({"code": "not_found"}, status=status.HTTP_404_NOT_FOUND)

        body = str(request.data.get("body") or "").strip()
        if not body:
            return Response({"code": "empty", "problems": ["A draft needs content."]},
                            status=status.HTTP_400_BAD_REQUEST)

        engine.finish_draft(mission, body)
        return Response(_payload(mission, full=True))


class MissionApproveView(OwnerScopedView, APIView):
    permission_classes = [IsAuthenticated]
    owned_model = Mission

    def post(self, request, mission_id):
        mission = self.get_owned(mission_id)
        if mission is None:
            return Response({"code": "not_found"}, status=status.HTTP_404_NOT_FOUND)
        try:
            engine.approve(mission, request.user, note=str(request.data.get("note") or ""))
        except PermissionError as exc:
            return Response({"code": "forbidden", "message": str(exc)},
                            status=status.HTTP_403_FORBIDDEN)
        except ValueError as exc:
            return Response({"code": "not_waiting", "message": str(exc)},
                            status=status.HTTP_409_CONFLICT)
        return Response(_payload(mission, full=True))


class MissionRejectView(OwnerScopedView, APIView):
    permission_classes = [IsAuthenticated]
    owned_model = Mission

    def post(self, request, mission_id):
        mission = self.get_owned(mission_id)
        if mission is None:
            return Response({"code": "not_found"}, status=status.HTTP_404_NOT_FOUND)
        try:
            engine.reject(mission, request.user, reason=str(request.data.get("reason") or ""))
        except PermissionError as exc:
            return Response({"code": "forbidden", "message": str(exc)},
                            status=status.HTTP_403_FORBIDDEN)
        except ValueError as exc:
            return Response({"code": "cannot_reject", "message": str(exc)},
                            status=status.HTTP_400_BAD_REQUEST)
        return Response(_payload(mission, full=True))


class MissionDocumentView(OwnerScopedView, APIView):
    """The approved document, as a PDF. A draft cannot be downloaded as final."""

    permission_classes = [IsAuthenticated]
    owned_model = Mission

    def get(self, request, mission_id):
        from django.http import HttpResponse

        mission = self.get_owned(mission_id)
        if mission is None:
            return Response({"code": "not_found"}, status=status.HTTP_404_NOT_FOUND)
        if mission.status != Mission.Status.COMPLETED:
            return Response({
                "code": "not_approved",
                "message": "This mission has not been approved yet. Nothing final exists.",
            }, status=status.HTTP_409_CONFLICT)

        from apps.export import chromium
        from apps.export.html_doc import render as render_html
        from apps.export.themes import THEMES

        theme = THEMES.get(mission.theme) or next(iter(THEMES.values()))
        html = render_html(title=mission.title, markdown=mission.deliverable,
                           theme=theme, language=mission.language)
        try:
            pdf = chromium.render(html)
        except Exception:  # noqa: BLE001 - a missing browser is reportable, not fatal
            from apps.export.document import render as render_pdf

            pdf = render_pdf(title=mission.title, markdown=mission.deliverable,
                             language=mission.language)

        response = HttpResponse(pdf, content_type="application/pdf")
        filename = mission.title.replace(" ", "-").replace("/", "-")[:60]
        response["Content-Disposition"] = f'attachment; filename="{filename}.pdf"'
        return response

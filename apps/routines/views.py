"""GET /v1/routines — the cards, if any. POST to opt in or out."""
from __future__ import annotations

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.routines.models import Finding, Routine


class RoutineView(APIView):
    """The check-in setting, and whatever it has found."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        routine, _ = Routine.objects.get_or_create(
            owner=request.user, kind=Routine.Kind.DEADLINES)
        findings = routine.findings.filter(status=Finding.Status.NEW)[:10]
        return Response({
            "routine": {
                "kind": routine.kind,
                "enabled": routine.enabled,
                "last_run_at": routine.last_run_at,
                "last_success_at": routine.last_success_at,
            },
            "findings": [
                {"id": str(f.id), "title": f.title, "body": f.body,
                 "suggestion": f.suggestion, "created_at": f.created_at}
                for f in findings
            ],
        })

    def post(self, request):
        """Turn the check-in on or off. Off is the default, and off is respected."""
        routine, _ = Routine.objects.get_or_create(
            owner=request.user, kind=Routine.Kind.DEADLINES)
        enabled = bool(request.data.get("enabled"))
        routine.enabled = enabled
        routine.save(update_fields=["enabled", "updated_at"])
        return Response({"enabled": routine.enabled}, status=status.HTTP_200_OK)

    def delete(self, request):
        """Dismiss a finding. It stops appearing; the routine keeps running."""
        finding_id = request.data.get("id") or request.query_params.get("id")
        updated = Finding.objects.filter(
            routine__owner=request.user, id=finding_id, status=Finding.Status.NEW,
        ).update(status=Finding.Status.DISMISSED)
        if not updated:
            return Response({"code": "not_found"}, status=status.HTTP_404_NOT_FOUND)
        return Response({"status": "dismissed"})

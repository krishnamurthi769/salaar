"""Operational endpoints."""
from __future__ import annotations

from django.http import HttpResponse
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.ops.cost import CostGuard
from apps.ops.engine import engine_report
from apps.ops.metrics import registry


class MetricsView(APIView):
    """GET /v1/metrics — Prometheus text. Staff only: it describes the internals."""

    permission_classes = [IsAdminUser]

    def get(self, request):
        return HttpResponse(registry.render(), content_type="text/plain; version=0.0.4")


class CostView(APIView):
    """GET /v1/cost — the current budget position. Staff only."""

    permission_classes = [IsAdminUser]

    def get(self, request):
        return Response(CostGuard().report())


class EngineView(APIView):
    """GET /v1/engine — which models, which agents, which capabilities are live."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(engine_report())


class PublicUsageView(APIView):
    """GET /v1/usage/public — the numbers behind the "built on" page.

    Public and aggregate: how much has run, how fast, in how many languages. No user data,
    no prompts, no document titles — the figures were never personal.
    """

    permission_classes = []
    authentication_classes = []

    def get(self, request):
        from apps.ops.usage import public_totals

        try:
            days = max(1, min(365, int(request.query_params.get("days", 30))))
        except (TypeError, ValueError):
            days = 30
        return Response(public_totals(days=days))


class HealthView(APIView):
    """GET /v1/ops/health — is it working right now?

    Public and aggregate: no user data, no prompts. Suitable for an uptime monitor, which
    is the cheapest thing you can point at a product and the first thing a partner checks.
    """

    permission_classes = []
    authentication_classes = []

    def get(self, request):
        from apps.ops.alerts import health

        report = health()
        # 503 when failing, so a plain uptime monitor treats it as down without any logic.
        status_code = 503 if report["state"] == "failing" else 200
        return Response(report, status=status_code)


class AlertsView(APIView):
    """GET /v1/ops/alerts — the last day of firings. Staff only."""

    permission_classes = [IsAdminUser]

    def get(self, request):
        from apps.ops.models import Alert

        alerts = list(Alert.objects.all()[:50])
        return Response({
            "count": len(alerts),
            "alerts": [
                {"rule": a.rule, "severity": a.severity, "title": a.title,
                 "detail": a.detail, "fired_at": a.fired_at,
                 "delivered": a.delivered, "delivery_error": a.delivery_error,
                 "acknowledged": a.acknowledged_at is not None}
                for a in alerts
            ],
        })


class IntelligenceOverviewView(APIView):
    """GET /v1/intelligence/overview — Production SALAAR intelligence metrics."""

    permission_classes = []
    authentication_classes = []

    def get(self, request):
        from apps.ops.intelligence import get_intelligence_overview

        return Response(get_intelligence_overview())


class IntelligenceModelsView(APIView):
    """GET /v1/intelligence/models — 22-category base model benchmark comparison."""

    permission_classes = []
    authentication_classes = []

    def get(self, request):
        from apps.ops.intelligence import get_base_model_benchmark

        filters = {
            "provider": request.query_params.get("provider"),
            "category": request.query_params.get("category"),
            "model": request.query_params.get("model"),
        }
        return Response(get_base_model_benchmark(filters=filters))


class IntelligenceSystemsView(APIView):
    """GET /v1/intelligence/systems — Multi-agent system vs single-agent baseline benchmark."""

    permission_classes = []
    authentication_classes = []

    def get(self, request):
        from apps.ops.intelligence import get_agent_system_benchmark

        return Response(get_agent_system_benchmark())


class IntelligencePlatformsView(APIView):
    """GET /v1/intelligence/platforms — 4-section product capability comparison."""

    permission_classes = []
    authentication_classes = []

    def get(self, request):
        from apps.ops.intelligence import get_product_comparison

        return Response(get_product_comparison())


class IntelligenceIndicView(APIView):
    """GET /v1/intelligence/indic — Dedicated Indian language & Hinglish laboratory."""

    permission_classes = []
    authentication_classes = []

    def get(self, request):
        from apps.ops.intelligence import get_indic_laboratory

        return Response(get_indic_laboratory())


class IntelligencePositioningView(APIView):
    """GET /v1/intelligence/positioning — Product positioning, personas, advantages, and limitations."""

    permission_classes = []
    authentication_classes = []

    def get(self, request):
        from apps.ops.intelligence import get_why_salaar_positioning

        return Response(get_why_salaar_positioning())

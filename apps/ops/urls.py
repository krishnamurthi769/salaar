from django.urls import path

from apps.ops.views import (
    AlertsView,
    CostView,
    EngineView,
    HealthView,
    IntelligenceIndicView,
    IntelligenceModelsView,
    IntelligenceOverviewView,
    IntelligencePlatformsView,
    IntelligencePositioningView,
    IntelligenceSystemsView,
    MetricsView,
    PublicUsageView,
)

urlpatterns = [
    path("metrics", MetricsView.as_view(), name="metrics"),
    path("usage/public", PublicUsageView.as_view(), name="usage-public"),
    path("ops/health", HealthView.as_view(), name="ops-health"),
    path("ops/alerts", AlertsView.as_view(), name="ops-alerts"),
    path("cost", CostView.as_view(), name="cost"),
    path("engine", EngineView.as_view(), name="engine"),
    path("intelligence/overview", IntelligenceOverviewView.as_view(), name="intelligence-overview"),
    path("intelligence/models", IntelligenceModelsView.as_view(), name="intelligence-models"),
    path("intelligence/systems", IntelligenceSystemsView.as_view(), name="intelligence-systems"),
    path("intelligence/platforms", IntelligencePlatformsView.as_view(), name="intelligence-platforms"),
    path("intelligence/indic", IntelligenceIndicView.as_view(), name="intelligence-indic"),
    path("intelligence/positioning", IntelligencePositioningView.as_view(), name="intelligence-positioning"),
]

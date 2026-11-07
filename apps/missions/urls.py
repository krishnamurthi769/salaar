from django.urls import path

from apps.missions.views import (
    MissionApproveView,
    MissionDetailView,
    MissionDocumentView,
    MissionDraftView,
    MissionListCreateView,
    MissionRejectView,
    MissionRunView,
)

urlpatterns = [
    path("missions", MissionListCreateView.as_view(), name="missions"),
    path("missions/<uuid:mission_id>", MissionDetailView.as_view(), name="mission"),
    path("missions/<uuid:mission_id>/run", MissionRunView.as_view(), name="mission-run"),
    path("missions/<uuid:mission_id>/draft", MissionDraftView.as_view(), name="mission-draft"),
    path("missions/<uuid:mission_id>/approve", MissionApproveView.as_view(),
         name="mission-approve"),
    path("missions/<uuid:mission_id>/reject", MissionRejectView.as_view(),
         name="mission-reject"),
    path("missions/<uuid:mission_id>/document", MissionDocumentView.as_view(),
         name="mission-document"),
]

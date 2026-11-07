from django.urls import path

from apps.agents.views import (
    ActionApprovalSerializer,
    AgentDetailView,
    AgentListView,
    ApprovalDecisionView,
    ApprovalListView,
    MemoryDetailView,
    MemoryListView,
    RunCancelView,
    RunDetailView,
    RunReplayView,
    RunResumeView,
)

urlpatterns = [
    path("agents", AgentListView.as_view(), name="agent-list"),
    path("agents/<uuid:pk>", AgentDetailView.as_view(), name="agent-detail"),
    path("runs/<uuid:pk>", RunDetailView.as_view(), name="run-detail"),
    path("runs/<uuid:pk>/resume", RunResumeView.as_view(), name="run-resume"),
    path("runs/<uuid:pk>/cancel", RunCancelView.as_view(), name="run-cancel"),
    path("runs/<uuid:pk>/replay", RunReplayView.as_view(), name="run-replay"),
    path("approvals", ApprovalListView.as_view(), name="approval-list"),
    path("approvals/<uuid:pk>/decision", ApprovalDecisionView.as_view(), name="approval-decision"),
    path("memories", MemoryListView.as_view(), name="memory-list"),
    path("memories/<uuid:pk>", MemoryDetailView.as_view(), name="memory-detail"),
]

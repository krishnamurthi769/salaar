from django.urls import path

from apps.knowledge.views import (
    DocumentChunksView,
    DocumentDetailView,
    DocumentListCreateView,
    DocumentReprocessView,
    SearchView,
    SourceListView,
    SourceRefreshView,
)

urlpatterns = [
    path("documents", DocumentListCreateView.as_view(), name="document-list"),
    path("documents/<uuid:pk>", DocumentDetailView.as_view(), name="document-detail"),
    path("documents/<uuid:pk>/chunks", DocumentChunksView.as_view(), name="document-chunks"),
    path("documents/<uuid:pk>/reprocess", DocumentReprocessView.as_view(), name="document-reprocess"),
    path("search", SearchView.as_view(), name="search"),
    path("sources", SourceListView.as_view(), name="source-list"),
    path("sources/<str:name>/refresh", SourceRefreshView.as_view(),
         name="source-refresh"),
]

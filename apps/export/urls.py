from django.urls import path

from apps.export.views import ExportPdfView, ThemeListView

urlpatterns = [
    path("export/pdf", ExportPdfView.as_view(), name="export-pdf"),
    path("export/themes", ThemeListView.as_view(), name="export-themes"),
]

"""Root URL configuration. Everything the product exposes lives under /v1/."""
import os
from django.conf import settings
from django.contrib import admin
from django.http import FileResponse, Http404
from django.urls import include, path, re_path

def serve_media_download(request, path):
    """Securely streams media and deliverables with verified attachment headers."""
    media_root = os.path.normpath(str(settings.MEDIA_ROOT))
    full_path = os.path.normpath(os.path.join(media_root, path))
    if not full_path.startswith(media_root):
        raise Http404("Invalid file path")
    if not os.path.exists(full_path) or not os.path.isfile(full_path):
        raise Http404("File not found on server")

    ext = os.path.splitext(full_path)[1].lower()
    content_types = {
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".pdf": "application/pdf",
    }
    content_type = content_types.get(ext, "application/octet-stream")
    filename = os.path.basename(full_path)
    response = FileResponse(open(full_path, "rb"), content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Access-Control-Allow-Origin"] = "*"
    return response

urlpatterns = [
    path("admin/", admin.site.urls),
    path("v1/", include("apps.core.urls")),
    path("v1/auth/", include("apps.accounts.urls")),
    path("v1/", include("apps.organisations.urls")),
    path("v1/", include("apps.pipeline.urls")),
    path("v1/", include("apps.knowledge.urls")),
    path("v1/", include("apps.agents.urls")),
    path("v1/", include("apps.billing.urls")),
    path("v1/", include("apps.conversations.urls")),
    path("v1/", include("apps.ops.urls")),
    path("v1/", include("apps.speech.urls")),
    path("v1/", include("apps.export.urls")),
    path("v1/", include("apps.routines.urls")),
    path("v1/", include("apps.missions.urls")),
    re_path(r"^media/(?P<path>.*)$", serve_media_download),
    re_path(r"^v1/deliverables/download/(?P<path>.*)$", serve_media_download),
]

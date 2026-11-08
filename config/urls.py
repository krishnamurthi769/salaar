"""Root URL configuration. Everything the product exposes lives under /v1/."""
from pathlib import Path

from django.contrib import admin
from django.http import FileResponse, Http404, HttpResponseForbidden
from django.urls import include, path, re_path

from apps.core.signed_media import verify_media_token

#: Prefixes that must never be served from the public media route. Private uploads have
#: owner-scoped endpoints (e.g. /v1/attachments/{id}/file) that check who is asking.
_PRIVATE_MEDIA_PREFIXES = ("attachments/", "documents/")

_CONTENT_TYPES = {
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".webp": "image/webp", ".pdf": "application/pdf",
}


def serve_media_download(request, path):
    """Stream a generated file to whoever holds a valid signed link.

    The files under MEDIA_ROOT are not public (D-02): a valid, unexpired signature bound to
    this exact path is required. The resolved path can never leave MEDIA_ROOT (D-03), and
    private uploads are refused here outright.
    """
    from django.conf import settings

    relpath = str(path).replace("\\", "/").lstrip("/")
    if any(relpath.startswith(prefix) for prefix in _PRIVATE_MEDIA_PREFIXES):
        raise Http404("Not found")

    if not verify_media_token(request.GET.get("token", ""), relpath):
        return HttpResponseForbidden("A valid signed link is required to download this file.")

    media_root = Path(str(settings.MEDIA_ROOT)).resolve()
    full_path = (media_root / relpath).resolve()
    # Strict containment: the resolved file must sit inside MEDIA_ROOT, not a sibling or
    # parent. A string prefix check let "…/media_secret" pass; this does not.
    if not full_path.is_relative_to(media_root):
        raise Http404("Invalid file path")
    if not full_path.is_file():
        raise Http404("File not found on server")

    content_type = _CONTENT_TYPES.get(full_path.suffix.lower(), "application/octet-stream")
    disposition = "inline" if content_type.startswith("image/") else "attachment"
    response = FileResponse(open(full_path, "rb"), content_type=content_type)
    response["Content-Disposition"] = f'{disposition}; filename="{full_path.name}"'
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

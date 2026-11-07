"""POST /v1/export/pdf — the answer as a document."""
from __future__ import annotations

import logging

from django.http import HttpResponse
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.export import chromium
from apps.export.document import render as render_reportlab
from apps.export.html_doc import render as render_html
from apps.export.themes import catalogue
from apps.export.themes import get as get_theme
from apps.pipeline.language import SUPPORTED

MAX_CHARS = 40000

logger = logging.getLogger("salaar.export")


class ExportPdfView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        text = (request.data.get("markdown") or request.data.get("text") or "").strip()
        if not text:
            return Response(
                {"code": "no_text", "message": "Send the answer as 'markdown'.",
                 "retryable": False, "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(text) > MAX_CHARS:
            return Response(
                {"code": "text_too_long",
                 "message": "That answer is too long to export. Ask for a shorter version.",
                 "retryable": False, "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        language = request.data.get("language") or "en-IN"
        title = (request.data.get("title") or "Salaar").strip()[:120]
        theme = get_theme(request.data.get("theme"))
        language_name = SUPPORTED.get(language, SUPPORTED["en-IN"]).name

        # Print through Chrome first: it shapes Indic scripts correctly, which ReportLab
        # cannot. The fallback keeps exports working on a machine with no browser.
        try:
            html = render_html(
                title=title, markdown=text, theme=theme, language=language,
                as_of=request.data.get("as_of") or "",
                subject=request.data.get("subject") or "",
            )
            pdf = chromium.render(html)
            used = "chromium"
        except chromium.BrowserUnavailable:
            pdf = render_reportlab(title=title, markdown=text, language=language_name)
            used = "reportlab"
        except chromium.RenderFailed as exc:
            logger.warning("print failed, falling back", extra={
                "event": "export_print_failed", "error": str(exc)[:200]})
            pdf = render_reportlab(title=title, markdown=text, language=language_name)
            used = "reportlab"

        safe = "".join(c for c in title if c.isalnum() or c in " -_").strip() or "salaar"
        response = HttpResponse(pdf, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{safe}.pdf"'
        # Which renderer produced it, so a support question can be answered.
        response["X-Salaar-Renderer"] = used
        response["X-Salaar-Theme"] = theme.id
        return response


class ThemeListView(APIView):
    """GET /v1/export/themes — what the picker offers.

    Public: a person choosing a look has not sent anything, and the list is not sensitive.
    """

    permission_classes = []

    def get(self, request):
        return Response({"themes": catalogue(), "default": "arch"})

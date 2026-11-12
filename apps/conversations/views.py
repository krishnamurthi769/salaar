"""Conversation history endpoints."""
from __future__ import annotations

import base64
import io
import mimetypes
from pathlib import Path

from django.core.files.base import ContentFile
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from rest_framework import status
from rest_framework.generics import ListAPIView, RetrieveDestroyAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.conversations.models import Conversation, ConversationAttachment
from apps.conversations.serializers import (
    ConversationAttachmentSerializer,
    ConversationDetailSerializer,
    ConversationSerializer,
    ConversationUpdateSerializer,
)
from apps.knowledge.extract import (
    MaliciousFileRejected,
    UnsupportedDocumentType,
    validate_file_security,
)
from apps.knowledge.segments import extract_segments
from apps.organisations.scoped import org_for


class ConversationListView(ListAPIView):
    """GET /v1/conversations — the sidebar: searchable, pinned first, newest next."""

    permission_classes = [IsAuthenticated]
    serializer_class = ConversationSerializer

    def get_queryset(self):
        org = org_for(self.request)
        if org:
            base = Conversation.objects.filter(
                Q(organization=org) | Q(user=self.request.user, organization__isnull=True)
            )
        else:
            base = Conversation.objects.filter(user=self.request.user)
        queryset = (
            base.annotate(message_count=Count("messages"))
            .order_by("-pinned", "-updated_at")
        )
        search = self.request.query_params.get("q")
        if search:
            queryset = queryset.filter(title__icontains=search)
        folder = self.request.query_params.get("folder")
        if folder:
            queryset = queryset.filter(folder=folder)
        return queryset


class ConversationDetailView(RetrieveUpdateDestroyAPIView):
    """GET /v1/conversations/{id} — full transcript. PATCH — rename/pin. DELETE — remove."""

    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        if self.request.method in ("PUT", "PATCH"):
            return ConversationUpdateSerializer
        return ConversationDetailSerializer

    def get_queryset(self):
        org = org_for(self.request)
        if org:
            base = Conversation.objects.filter(
                Q(organization=org) | Q(user=self.request.user, organization__isnull=True)
            )
        else:
            base = Conversation.objects.filter(user=self.request.user)
        return (
            base.annotate(message_count=Count("messages"))
            .prefetch_related("messages")
        )


def _make_thumbnail(image_bytes: bytes, max_dim: int = 160) -> tuple[str, int, int]:
    """Generates a compact data-URI thumbnail and returns (data_uri, width, height)."""
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(image_bytes))
        width, height = img.size
        img_thumb = img.copy()
        img_thumb.thumbnail((max_dim, max_dim))
        buf = io.BytesIO()
        fmt = "JPEG" if img.format in ("JPEG", "JPG") else "PNG"
        if fmt == "JPEG" and img_thumb.mode in ("RGBA", "P"):
            img_thumb = img_thumb.convert("RGB")
        img_thumb.save(buf, format=fmt, quality=85)
        thumb_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        mime = "image/jpeg" if fmt == "JPEG" else "image/png"
        return f"data:{mime};base64,{thumb_b64}", width, height
    except Exception:
        return "", 0, 0


class ConversationAttachmentUploadView(APIView):
    """POST /v1/attachments — upload a file or image for conversation context."""

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}

    def post(self, request):
        upload = request.FILES.get("file")
        if not upload:
            return Response(
                {"code": "missing_file", "message": "No file uploaded."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        filename = upload.name
        raw = upload.read()

        # 1. Validate security & signatures
        try:
            validate_file_security(filename, raw)
        except MaliciousFileRejected as exc:
            return Response(
                {"code": "malicious_file", "message": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ext = Path(filename).suffix.lower()
        is_image = ext in self.IMAGE_EXTENSIONS
        width, height = None, None
        thumbnail_uri = ""
        extracted_text = ""
        segments: list = []

        if is_image:
            try:
                from PIL import Image
                img = Image.open(io.BytesIO(raw))
                # Strict image format validation against extension
                expected_formats = {
                    ".png": "PNG",
                    ".jpg": "JPEG",
                    ".jpeg": "JPEG",
                    ".webp": "WEBP",
                }
                if img.format not in ("PNG", "JPEG", "WEBP"):
                    return Response(
                        {"code": "invalid_image", "message": f"Unsupported or corrupted image format: {img.format}"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if expected_formats.get(ext) != img.format:
                    return Response(
                        {"code": "mismatched_image", "message": f"File extension {ext} does not match image header {img.format}"},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                if img.width > 8192 or img.height > 8192:
                    return Response(
                        {"code": "image_too_large", "message": "Image dimensions exceed 8192x8192 limit."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                thumbnail_uri, width, height = _make_thumbnail(raw)
            except Exception as exc:
                return Response(
                    {"code": "corrupted_image", "message": f"Could not decode image: {exc}"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            # Text / Document parsing — format-aware, with structured provenance
            try:
                extraction = extract_segments(filename, raw, mime=upload.content_type or "")
                extracted_text = extraction.text
                segments = extraction.segments_json()
            except UnsupportedDocumentType as exc:
                return Response(
                    {"code": "unsupported_document", "message": str(exc)},
                    status=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                )
            except Exception as exc:
                return Response(
                    {"code": "extraction_error", "message": f"Could not parse document: {exc}"},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        content_type = upload.content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"

        attachment = ConversationAttachment(
            organization=org_for(request),
            user=request.user,
            filename=filename,
            content_type=content_type,
            file_size=len(raw),
            is_image=is_image,
            image_width=width,
            image_height=height,
            thumbnail_data_uri=thumbnail_uri,
            extracted_text=extracted_text,
            segments=segments,
        )
        attachment.file.save(filename, ContentFile(raw), save=True)

        return Response(
            ConversationAttachmentSerializer(attachment).data,
            status=status.HTTP_201_CREATED,
        )


class ConversationAttachmentDetailView(RetrieveDestroyAPIView):
    """GET / DELETE /v1/attachments/{id}."""

    permission_classes = [IsAuthenticated]
    serializer_class = ConversationAttachmentSerializer

    def get_queryset(self):
        org = org_for(self.request)
        if org:
            return ConversationAttachment.objects.filter(
                Q(organization=org) | Q(user=self.request.user, organization__isnull=True)
            )
        return ConversationAttachment.objects.filter(user=self.request.user)


class ConversationAttachmentFileView(APIView):
    """GET /v1/attachments/{id}/file — download raw attachment binary securely."""

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        org = org_for(request)
        qs = ConversationAttachment.objects.filter(pk=pk)
        if org:
            qs = qs.filter(Q(organization=org) | Q(user=request.user, organization__isnull=True))
        else:
            qs = qs.filter(user=request.user)

        attachment = qs.first()
        if not attachment or not attachment.file:
            raise Http404("Attachment not found or access denied.")

        response = HttpResponse(attachment.file.read(), content_type=attachment.content_type)
        response["Content-Disposition"] = f'inline; filename="{attachment.filename}"'
        return response


class ConversationAgentActivityView(APIView):
    """GET /v1/conversations/{id}/agent-activity — the tools that ACTUALLY ran for each
    message, so the agent panel can be restored truthfully on reload. Only recorded tool
    calls are returned, scoped to the owner; raw arguments are never exposed."""

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        org = org_for(request)
        qs = Conversation.objects.filter(pk=pk)
        if org:
            qs = qs.filter(Q(organization=org) | Q(user=request.user, organization__isnull=True))
        else:
            qs = qs.filter(user=request.user)
        conversation = qs.first()
        if conversation is None:
            raise Http404("Conversation not found or access denied.")

        from apps.agents.models import AgentRun

        runs = (
            AgentRun.objects.filter(message__conversation=conversation, owner=request.user)
            .prefetch_related("tool_calls")
        )
        activity = []
        for run in runs:
            tools = [
                {"tool": call.tool, "status": call.status, "ms": call.latency_ms}
                for call in run.tool_calls.all().order_by("created_at")
            ]
            if tools:
                activity.append({"message_id": str(run.message_id), "tools": tools})
        return Response(activity)


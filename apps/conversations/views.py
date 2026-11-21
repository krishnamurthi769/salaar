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
from apps.core.owned import OwnerScopedView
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


class ConversationListView(OwnerScopedView, ListAPIView):
    """GET /v1/conversations — the sidebar: searchable, pinned first, newest next.

    DEF-001: the requester's own conversations only, even inside a shared organisation."""

    permission_classes = [IsAuthenticated]
    serializer_class = ConversationSerializer
    owned_model = Conversation

    def get_queryset(self):
        queryset = (
            self.owned_queryset().annotate(message_count=Count("messages", filter=Q(messages__replaced_at__isnull=True)))
            .order_by("-pinned", "-updated_at")
        )
        search = self.request.query_params.get("q")
        if search:
            queryset = queryset.filter(title__icontains=search)
        folder = self.request.query_params.get("folder")
        if folder:
            queryset = queryset.filter(folder=folder)
        return queryset


class ConversationDetailView(OwnerScopedView, RetrieveUpdateDestroyAPIView):
    """GET /v1/conversations/{id} — full transcript. PATCH — rename/pin. DELETE — remove."""

    permission_classes = [IsAuthenticated]
    owned_model = Conversation

    def get_serializer_class(self):
        if self.request.method in ("PUT", "PATCH"):
            return ConversationUpdateSerializer
        return ConversationDetailSerializer

    def get_queryset(self):
        return (
            self.owned_queryset().annotate(message_count=Count("messages", filter=Q(messages__replaced_at__isnull=True)))
            .prefetch_related("messages", "messages__attachments",
                              # KEEP-FILE-01: each file's kept state, without a query per file
                              "messages__attachments__persisted_knowledge_documents",
                              "messages__attachments__knowledge_documents")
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


class ConversationAttachmentUploadView(OwnerScopedView, APIView):
    """POST /v1/attachments — upload a file or image for conversation context. Creates the requester's own row."""

    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]
    owned_model = ConversationAttachment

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
        except UnsupportedDocumentType:
            # UPLOAD-SIZE-01: the size check raises this for a file over 25 MB. It used to escape as a 500;
            # it is a clear 413 the chat already words as "too large".
            return Response(
                {"code": "file_too_large", "message": "This file is larger than 25 MB."},
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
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


class ConversationAttachmentDetailView(OwnerScopedView, RetrieveDestroyAPIView):
    """GET / DELETE /v1/attachments/{id}. DEF-001: the requester's own attachments only."""

    permission_classes = [IsAuthenticated]
    serializer_class = ConversationAttachmentSerializer
    owned_model = ConversationAttachment


class ConversationAttachmentFileView(OwnerScopedView, APIView):
    """GET /v1/attachments/{id}/file — download raw attachment binary securely. DEF-001: own files only."""

    permission_classes = [IsAuthenticated]
    owned_model = ConversationAttachment

    def get(self, request, pk):
        attachment = self.get_owned(pk)
        if not attachment or not attachment.file:
            raise Http404("Attachment not found or access denied.")

        response = HttpResponse(attachment.file.read(), content_type=attachment.content_type)
        response["Content-Disposition"] = f'inline; filename="{attachment.filename}"'
        return response


class ConversationAttachmentKeepView(OwnerScopedView, APIView):
    """POST /v1/attachments/{id}/keep - KEEP-FILE-01 (SIGN-31): keep this chat file in your Documents, so your future
    answers and your agents can use it. Your own files only (404 otherwise); photos and scans cannot be kept yet (422,
    in plain words). Only you can see a kept file (private, as any Documents upload)."""

    permission_classes = [IsAuthenticated]
    owned_model = ConversationAttachment

    def post(self, request, pk):
        import logging

        from apps.knowledge.knowledge_ingestion import keep_state
        from apps.knowledge.tasks import keep_attachment_task
        from apps.pipeline.context import attachment_readability

        attachment = self.get_owned(pk)
        if attachment is None:
            return Response({"code": "not_found", "message": "That file is not yours or no longer exists."},
                            status=status.HTTP_404_NOT_FOUND)
        is_photo = attachment.is_image or (attachment.content_type or "").startswith("image/")
        if is_photo:
            return Response({"code": "cannot_keep_photo", "message": "Photos can't be kept yet."},
                            status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        if attachment_readability(attachment)[0] == 0:
            return Response({"code": "cannot_keep_scan",
                             "message": "Scans can't be kept yet — SALAAR can't read them."},
                            status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        before = keep_state(attachment)
        if before["state"] in ("kept", "keeping"):
            return Response({**before, "already": True})
        try:
            keep_attachment_task.delay(str(attachment.id))
        except Exception:  # noqa: BLE001 - the state below says what happened; the chat file is untouched
            logging.getLogger("salaar.knowledge").exception("keeping a chat file failed")
        attachment.refresh_from_db()   # the same row, re-read after the task (not a new lookup)
        after = keep_state(attachment)
        if after["state"] == "not_kept":
            after = {**after, "state": "failed", "reason": "SALAAR could not keep this file. Try again later."}
        return Response({**after, "already": False},
                        status=status.HTTP_200_OK if after["state"] != "keeping" else status.HTTP_202_ACCEPTED)


class ConversationAgentActivityView(OwnerScopedView, APIView):
    """GET /v1/conversations/{id}/agent-activity — the tools that ACTUALLY ran for each
    message, so the agent panel can be restored truthfully on reload. Only recorded tool
    calls are returned, scoped to the owner; raw arguments are never exposed."""

    permission_classes = [IsAuthenticated]
    owned_model = Conversation

    def get(self, request, pk):
        conversation = self.get_owned(pk)
        if conversation is None:
            raise Http404("Conversation not found or access denied.")

        from apps.agents.models import AgentRun

        runs = (
            AgentRun.objects.owned_by(request.user).filter(message__conversation=conversation)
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


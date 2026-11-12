"""Document management, a retrieval debug endpoint, and the connector surface."""
from __future__ import annotations

import logging

from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import ListAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.logging import log_extra
from apps.knowledge.extract import UnsupportedDocumentType, extract_text
from apps.knowledge.ingestion import IngestionError, create_document, process_document
from apps.knowledge.knowledge_ingestion import delete_knowledge_document
from apps.knowledge.models import Chunk, Document, KnowledgeSource
from apps.knowledge.retrieval import retrieve
from apps.knowledge.serializers import (
    ChunkSerializer,
    DocumentSerializer,
    DocumentUploadSerializer,
    KnowledgeSourceSerializer,
    SearchSerializer,
)
from apps.knowledge.sources import refresh_source, system_owner
from apps.knowledge.tasks import process_document_task
from apps.organisations.scoped import for_org, org_for

logger = logging.getLogger("salaar.sources")


class DocumentListCreateView(ListAPIView):
    """GET: list your documents. POST: upload a file or inline text for ingestion."""

    permission_classes = [IsAuthenticated]
    serializer_class = DocumentSerializer
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get_queryset(self):
        user = self.request.user
        org = org_for(self.request)
        # Privacy enforcement: A user sees their own documents (private or shared),
        # plus explicitly shared documents. A private document belonging to another
        # organization member is NEVER exposed merely because they share an organization.
        org_filter = (Q(organization=org) | Q(organization__isnull=True)) if org else Q()
        base = Document.objects.filter(
            org_filter & (Q(owner=user) | Q(visibility=Document.Visibility.SHARED))
        )

        collection = self.request.query_params.get("collection")
        if collection:
            base = base.filter(collection=collection)

        status_param = self.request.query_params.get("status")
        if status_param:
            base = base.filter(status=status_param)

        q = self.request.query_params.get("q")
        if q:
            base = base.filter(Q(title__icontains=q) | Q(source__icontains=q))

        return (
            base.annotate(chunk_count=Count("chunks"))
            .order_by("-created_at")
        )

    def post(self, request):
        payload = DocumentUploadSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data

        try:
            if data.get("file"):
                upload = data["file"]
                raw = upload.read()
                # Extract now (local, fast) so a bad file is refused immediately rather
                # than failing in a queue where the person never sees why.
                body = extract_text(upload.name, raw)
                title = data.get("title") or upload.name
            else:
                body = data["text"]
                title = data.get("title") or "Untitled document"

            document = create_document(
                owner=request.user,
                organization=org_for(request),
                title=title,
                collection=data.get("collection", "general"),
                text=body,
                source=data.get("source", ""),
                source_date=data.get("source_date"),
                sensitivity=data["sensitivity"],
            )
            # Index in the background. Tests run Celery eagerly, so the same code path is
            # exercised synchronously there.
            process_document_task.delay(str(document.id))
            document.refresh_from_db()
        except UnsupportedDocumentType as exc:
            return Response(
                {"code": "unsupported_document", "message": str(exc), "retryable": False,
                 "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            )
        except IngestionError as exc:
            # The text was fine; preparing it for search was not. Say which, so the person
            # can act — a raw 404 from an embeddings endpoint tells them nothing.
            return Response(
                {"code": "ingestion_failed", "message": str(exc), "retryable": True,
                 "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        document.chunk_count = document.chunks.count()
        # 202: accepted and stored. It may already be indexed (eager mode) or still be
        # working (a real queue); the status field says which, and the client can poll.
        return Response(DocumentSerializer(document).data, status=status.HTTP_202_ACCEPTED)


class DocumentDetailView(RetrieveUpdateDestroyAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = DocumentSerializer

    def get_queryset(self):
        user = self.request.user
        org = org_for(self.request)
        org_filter = (Q(organization=org) | Q(organization__isnull=True)) if org else Q()
        base = Document.objects.filter(
            org_filter & (Q(owner=user) | Q(visibility=Document.Visibility.SHARED))
        )
        return base.annotate(chunk_count=Count("chunks"))

    def perform_destroy(self, instance):
        if instance.owner != self.request.user and not self.request.user.is_staff:
            raise PermissionDenied("You can only delete your own documents.")
        delete_knowledge_document(instance.id, user=self.request.user)

    def perform_update(self, serializer):
        if serializer.instance.owner != self.request.user and not self.request.user.is_staff:
            raise PermissionDenied("You can only update your own documents.")
        serializer.save()


class DocumentChunksView(ListAPIView):
    """GET /v1/documents/{id}/chunks — inspect chunked text, ordinals, and scopes."""

    permission_classes = [IsAuthenticated]
    serializer_class = ChunkSerializer

    def get_queryset(self):
        user = self.request.user
        org = org_for(self.request)
        org_filter = (Q(organization=org) | Q(organization__isnull=True)) if org else Q()
        doc = get_object_or_404(
            Document.objects.filter(
                org_filter & (Q(owner=user) | Q(visibility=Document.Visibility.SHARED))
            ),
            pk=self.kwargs["pk"],
        )
        return doc.chunks.all().order_by("ordinal")


class DocumentReprocessView(APIView):
    """POST /v1/documents/{id}/reprocess — re-run ingestion if processing failed or needs refresh."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        user = request.user
        org = org_for(request)
        org_filter = (Q(organization=org) | Q(organization__isnull=True)) if org else Q()
        doc = get_object_or_404(
            Document.objects.filter(
                org_filter & (Q(owner=user) | Q(visibility=Document.Visibility.SHARED))
            ),
            pk=pk,
        )
        if doc.owner != user and not user.is_staff:
            return Response(
                {"detail": "You can only reprocess your own documents."},
                status=status.HTTP_403_FORBIDDEN,
            )
        # Clear old chunks if re-indexing
        if doc.chunks.exists():
            doc.chunks.all().delete()
        doc.status = Document.Status.PENDING
        doc.failure_reason = ""
        doc.save(update_fields=["status", "failure_reason", "updated_at"])

        process_document_task.delay(str(doc.id))
        doc.refresh_from_db()
        return Response(DocumentSerializer(doc).data, status=status.HTTP_202_ACCEPTED)


#: Backward compatibility alias
DocumentListView = DocumentListCreateView


class SearchView(APIView):
    """POST /v1/search — inspect what retrieval would return, without generating."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        payload = SearchSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        result = retrieve(
            query=payload.validated_data["query"],
            owner=request.user,
            top_k=payload.validated_data["top_k"],
        )
        return Response({
            "as_of": result.as_of.date().isoformat() if result.as_of else None,
            "stale_count": result.stale_count,
            "candidates": result.candidates,
            "evidence": [
                {
                    "score": item.score,
                    "title": item.title,
                    "source_ref": item.source_ref,
                    "stale": item.stale,
                    "text": item.text[:400],
                }
                for item in result.evidence
            ],
        })


def _visible_to(user):
    """Everyone sees the shared corpus; you also see the connectors you own."""
    queryset = KnowledgeSource.objects.all()
    if user.is_staff:
        return queryset
    return queryset.filter(visibility=Document.Visibility.SHARED) | queryset.filter(owner=user)


class SourceListView(APIView):
    """GET /v1/sources — what feeds the knowledge base. POST — connect a new one.

    Anyone authenticated may *see* which sources feed the shared corpus, because that
    is what makes an answer trustworthy. Only a staff account may change a shared
    source; a non-staff account can connect its own feed, and it stays private.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        sources = _visible_to(request.user).distinct().order_by("name")
        serializer = KnowledgeSourceSerializer(sources, many=True,
                                               context={"request": request})
        return Response({"sources": serializer.data})

    def post(self, request):
        serializer = KnowledgeSourceSerializer(data=request.data,
                                               context={"request": request})
        serializer.is_valid(raise_exception=True)

        is_staff = bool(request.user.is_staff)
        defaults = {
            "kind": serializer.validated_data["kind"],
            "url": serializer.validated_data.get("url", ""),
            "config": serializer.validated_data.get("config", {}) or {},
            "enabled": serializer.validated_data.get("enabled", True),
            "owner": system_owner() if is_staff else request.user,
            "visibility": (Document.Visibility.SHARED if is_staff
                           else Document.Visibility.PRIVATE),
            "access_scope": "public" if is_staff else "company_private",
            "sensitivity": (Document.Sensitivity.PUBLIC if is_staff
                            else Document.Sensitivity.COMPANY_PRIVATE),
        }
        source, created = KnowledgeSource.objects.update_or_create(
            name=serializer.validated_data["name"], defaults=defaults
        )
        logger.info("connector saved", extra=log_extra(
            event="connector_saved", source=source.name, created=created))
        return Response(
            KnowledgeSourceSerializer(source, context={"request": request}).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class SourceRefreshView(APIView):
    """POST /v1/sources/<name>/refresh — fetch it now."""

    permission_classes = [IsAuthenticated]

    def post(self, request, name):
        source = get_object_or_404(_visible_to(request.user).distinct(), name=name)
        if source.visibility == Document.Visibility.SHARED and not request.user.is_staff:
            return Response(
                {"detail": "Only an administrator can refresh a shared source."},
                status=status.HTTP_403_FORBIDDEN,
            )
        summary = refresh_source(source)
        return Response({
            "source": summary["source"],
            "created": summary["created"],
            "updated": summary["updated"],
            "unchanged": summary["unchanged"],
            "failed": summary["failed"],
            "status": str(summary["status"]),
            "error": summary["error"],
        })

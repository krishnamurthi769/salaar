"""The streaming chat endpoint."""
from __future__ import annotations

import logging
from collections.abc import Iterator

from django.db.models import Q
from django.http import StreamingHttpResponse
from rest_framework import status
from rest_framework.negotiation import DefaultContentNegotiation
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.conversations.serializers import ChatRequestSerializer
from apps.conversations.services import ensure_conversation
from apps.organisations.scoped import org_for
from apps.pipeline.pipeline import ChatPipeline
from apps.pipeline.streaming import sse
from apps.pipeline.idempotency import idempotency_guard, DistributedIdempotencyGuard

import threading
import time

logger = logging.getLogger("salaar.chat")

class IdempotencyGuard:
    """Enterprise distributed idempotency coordinator (Phase 06.3.7.5)."""

    @classmethod
    def acquire(cls, key: str, payload: Any = None, ttl_seconds: float = 60.0) -> bool:
        decision = idempotency_guard.acquire(key, payload or key, ttl_seconds=int(ttl_seconds))
        return decision.allowed

    @classmethod
    def release(cls, key: str) -> None:
        idempotency_guard.release(key)

    @classmethod
    def complete(cls, key: str, execution_id: str, payload: Any = None) -> None:
        idempotency_guard.complete(key, execution_id, payload or key)


MAX_MESSAGE_CHARS = 6000


class AlwaysStream(DefaultContentNegotiation):
    """This endpoint only ever answers in event-stream, so the Accept header is moot.

    Without this, a client that asks for the correct type — `Accept: text/event-stream`,
    as any standards-compliant SSE client does — was refused with a 406. The browser
    happened to send `*/*`, which is why it worked in the app and nowhere else.
    """

    def select_renderer(self, request, renderers, format_suffix=None):
        renderer = renderers[0]
        return renderer, renderer.media_type


def get_pipeline() -> ChatPipeline:
    return ChatPipeline()


class ChatView(APIView):
    """POST /v1/chat — stream the answer as server-sent events."""

    permission_classes = [IsAuthenticated]
    content_negotiation_class = AlwaysStream

    def post(self, request):
        payload = ChatRequestSerializer(data=request.data or {})
        if not payload.is_valid():
            return Response(
                {"code": "invalid_message", "message": "A non-empty 'message' is required.",
                 "retryable": False, "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        message = payload.validated_data["message"]
        idempotency_key = (
            request.headers.get("Idempotency-Key")
            or (request.data and request.data.get("idempotency_key"))
            or None
        )
        if idempotency_key and not IdempotencyGuard.acquire(str(idempotency_key)):
            return Response(
                {
                    "code": "duplicate_execution_in_flight",
                    "message": "A request with this Idempotency-Key is already in flight. Concurrent execution rejected.",
                    "retryable": True,
                    "trace_id": getattr(request, "correlation_id", None),
                },
                status=status.HTTP_409_CONFLICT,
            )

        # An explicit assignment: the user named the specialists they want.
        only_agents = payload.validated_data.get("agents") or None
        depth = payload.validated_data.get("depth") or None
        language = payload.validated_data.get("language") or None
        if len(message) > MAX_MESSAGE_CHARS:
            return Response(
                {"code": "message_too_long",
                 "message": f"Message exceeds {MAX_MESSAGE_CHARS} characters.",
                 "retryable": False, "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            )

        user = request.user
        org = org_for(request)
        conversation = ensure_conversation(
            user=user,
            conversation_id=payload.validated_data.get("conversation_id"),
            opening_message=message,
            organization=org,
        )

        attachment_ids = payload.validated_data.get("attachment_ids") or []
        attachments = []
        if attachment_ids:
            from apps.conversations.models import ConversationAttachment
            qs = ConversationAttachment.objects.filter(id__in=attachment_ids, user=user)
            if org:
                qs = qs.filter(Q(organization=org) | Q(organization__isnull=True))
            att_map = {str(a.id): a for a in qs}
            attachments = [att_map[str(aid)] for aid in attachment_ids if str(aid) in att_map]
            qs.filter(conversation__isnull=True).update(conversation=conversation)
        elif conversation is not None:
            # Multi-turn continuity: inherit attachments from immediate prior turn
            from apps.conversations.models import ConversationAttachment
            recent_atts = list(ConversationAttachment.objects.filter(
                conversation=conversation, user=user
            ).order_by("-created_at")[:5])
            if recent_atts:
                attachments = list(reversed(recent_atts))

        pipeline = get_pipeline()
        correlation_id = getattr(request, "correlation_id", None)

        exec_id = correlation_id or f"exec-{conversation.id}"

        def event_stream() -> Iterator[str]:
            # The conversation id goes first so the client can hold onto it even if
            # the stream is interrupted.
            yield sse("conversation", {
                "conversation_id": str(conversation.id),
                "title": conversation.title,
                "execution_id": exec_id,
            })
            try:
                for event, data in pipeline.run(message, owner=user,
                                                only_agents=only_agents, depth=depth, language=language,
                                                conversation=conversation,
                                                correlation_id=correlation_id,
                                                attachments=attachments):
                    yield sse(event, data)
            except Exception:  # noqa: BLE001 - never leak a stack trace into the stream
                # The client gets a clean error; we get the traceback.
                logger.exception("chat stream failed")
                yield sse("error", {
                    "code": "internal_error",
                    "message": "Something went wrong.",
                    "retryable": True,
                    "execution_id": exec_id,
                })
            finally:
                if idempotency_key:
                    IdempotencyGuard.release(str(idempotency_key))

        response = StreamingHttpResponse(event_stream(), content_type="text/event-stream")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"  # disable proxy buffering so tokens arrive live
        if correlation_id:
            response["X-Request-ID"] = correlation_id
        return response

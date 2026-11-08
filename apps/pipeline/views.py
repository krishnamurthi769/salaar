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
from apps.pipeline.idempotency import idempotency_guard
from apps.pipeline.pipeline import ChatPipeline
from apps.pipeline.streaming import sse

logger = logging.getLogger("salaar.chat")


class IdempotencyGuard:
    """Thin wrapper kept for backwards compatibility (imported by the qualification
    tests). The chat view now drives ``idempotency_guard`` directly so it can tell a
    concurrent in-flight retry, a payload collision and a completed replay apart.
    """

    @classmethod
    def acquire(cls, key: str, payload=None, ttl_seconds: float = 60.0) -> bool:
        decision = idempotency_guard.acquire(key, payload or key, ttl_seconds=int(ttl_seconds))
        return decision.allowed

    @classmethod
    def release(cls, key: str) -> None:
        idempotency_guard.release(key)

    @classmethod
    def complete(cls, key: str, execution_id: str, payload=None) -> None:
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
        trace_id = getattr(request, "correlation_id", None)

        # ---- Idempotency gate -------------------------------------------------
        # Checked BEFORE any side effect (no conversation is created, nothing is
        # charged) so a replayed or duplicated request is settled from the stored
        # result. The payload is hashed so the same key with different parameters is
        # a conflict, not a silent replay of the wrong answer.
        idempotency_key = (
            request.headers.get("Idempotency-Key")
            or (request.data and request.data.get("idempotency_key"))
            or None
        )
        idem_payload = {
            "u": user.id, "m": message, "a": only_agents, "d": depth,
            "l": language, "c": str(payload.validated_data.get("conversation_id") or ""),
        }
        if idempotency_key:
            decision = idempotency_guard.acquire(str(idempotency_key), idem_payload)
            if decision.status == "payload_mismatch":
                return Response(
                    {"code": "idempotency_key_conflict",
                     "message": "This Idempotency-Key was already used for a different request.",
                     "retryable": False, "trace_id": trace_id},
                    status=status.HTTP_409_CONFLICT,
                )
            if decision.status == "in_flight":
                return Response(
                    {"code": "duplicate_execution_in_flight",
                     "message": "A request with this Idempotency-Key is already in flight.",
                     "retryable": True, "trace_id": trace_id},
                    status=status.HTTP_409_CONFLICT,
                )
            if decision.status == "completed":
                return self._replay(decision.execution_id, user)
            # status == "acquired" → we own this execution; fall through.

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
            finished = False
            try:
                for event, data in pipeline.run(message, owner=user,
                                                only_agents=only_agents, depth=depth, language=language,
                                                conversation=conversation,
                                                correlation_id=correlation_id,
                                                attachments=attachments,
                                                idem_key=str(idempotency_key) if idempotency_key else None):
                    yield sse(event, data)
                finished = True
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
                # Mark the key completed ONLY when the run finished cleanly, so a later
                # retry replays the stored answer instead of re-executing. A failure or a
                # client disconnect releases the key, leaving the request safely retryable.
                if idempotency_key:
                    if finished:
                        # Store the conversation id so a replay can reconstruct the answer.
                        idempotency_guard.complete(str(idempotency_key), str(conversation.id), idem_payload)
                    else:
                        idempotency_guard.release(str(idempotency_key))

        response = StreamingHttpResponse(event_stream(), content_type="text/event-stream")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"  # disable proxy buffering so tokens arrive live
        if correlation_id:
            response["X-Request-ID"] = correlation_id
        return response

    def _replay(self, conversation_id, user) -> StreamingHttpResponse:
        """Replay a completed request's committed answer without re-executing or
        re-charging. The owner is enforced, so one user cannot replay another's result.
        """
        from apps.conversations.models import Conversation, Message

        conv = Conversation.objects.filter(id=conversation_id, user=user).first()

        def stream() -> Iterator[str]:
            if conv is None:
                # The record exists but the conversation is gone; acknowledge without charging.
                yield sse("done", {"status": "done", "replayed": True})
                return
            yield sse("conversation", {
                "conversation_id": str(conv.id),
                "title": conv.title,
                "execution_id": str(conv.id),
            })
            last = (Message.objects.filter(conversation=conv, role="assistant")
                    .order_by("-created_at", "-id").first())
            if last and last.content:
                yield sse("token", {
                    "text": last.content,
                    "provisional": False,
                    "verified": True,
                    "replayed": True,
                    "execution_id": str(conv.id),
                })
            yield sse("done", {"status": "done", "replayed": True, "execution_id": str(conv.id)})

        response = StreamingHttpResponse(stream(), content_type="text/event-stream")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        response["X-Idempotent-Replay"] = "true"
        return response

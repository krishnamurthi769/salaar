"""The streaming chat endpoint."""
from __future__ import annotations

import json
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


# ---- DEF-CC-021 (SIGN-18): a replay says exactly what the run said, never more -------------------------------
#: The events that carry what a founder reads as a run's outcome. They are stored with the idempotency key, so a
#: same-key retry shows the same block card, out-of-tokens card, error or question as the run itself did.
REPLAY_NOTICE_EVENTS = ("verification", "warning", "limit", "refusal", "error", "greet", "clarify")
#: Notices bigger than this are not stored; a replay then says the result was not recorded.
REPLAY_NOTICES_MAX_BYTES = 32 * 1024
REPLAY_NOT_RECORDED = ("This request was already handled, but its result wasn't recorded. "
                       "Ask your question again.")


class _OutcomeRecorder:
    """Watches one run's events and builds the outcome stored with its idempotency key.

    Never the answer text itself: a delivered answer is read back from the database by the id of the message this
    run wrote (the first assistant message after the ones that existed when the run started).
    """

    def __init__(self, conversation):
        from django.db.models import Max

        from apps.conversations.models import Message

        self.conversation = conversation
        self.seq_before = (Message.objects.filter(conversation=conversation, role="assistant")
                           .aggregate(seq=Max("seq"))["seq"] or 0)
        self.done: dict | None = None
        self.notices: list = []

    def note(self, event: str, data) -> None:
        if event == "done":
            self.done = dict(data or {})
        elif event in REPLAY_NOTICE_EVENTS:
            self.notices.append([event, data])

    def outcome(self) -> dict:
        from apps.conversations.models import Message

        done = self.done or {}
        written = (Message.objects.filter(conversation=self.conversation, role="assistant",
                                          seq__gt=self.seq_before).order_by("seq").first())
        # Stored as the client received it (`sse` serialises with default=str).
        notices = json.loads(json.dumps(self.notices, default=str))
        if len(json.dumps(notices)) > REPLAY_NOTICES_MAX_BYTES:
            notices = None
        outcome = {"status": done.get("status"), "message_id": str(written.id) if written else None,
                   "notices": notices}
        if "verified" in done:
            outcome["verified"] = done["verified"]
        return outcome


def _replacement(user, data, trace_id):
    """Item 5 (SIGN-29): the question an edit or a regenerate names, checked before anything runs or is charged.

    Returns (keyword arguments for the pipeline, the stored question's text for a regenerate, an error response)."""
    from apps.conversations.models import Message
    from apps.conversations.services import STALE_MESSAGE, latest_live_question

    regenerate_id, edit_id = data.get("regenerate_question"), data.get("edit_of")
    if not (regenerate_id or edit_id):
        return {}, None, None
    if regenerate_id and edit_id:
        return {}, None, Response(
            {"code": "invalid_request", "message": "Edit a question or regenerate an answer, not both at once.",
             "retryable": False, "trace_id": trace_id}, status=status.HTTP_400_BAD_REQUEST)
    target = (Message.objects.select_related("conversation")
              .filter(id=regenerate_id or edit_id, role=Message.Role.USER, conversation__user=user,
                      conversation_id=data.get("conversation_id"))
              .first())
    if target is None:
        return {}, None, Response(
            {"code": "not_found", "message": "That question is not in this conversation.",
             "retryable": False, "trace_id": trace_id}, status=status.HTTP_404_NOT_FOUND)
    latest = latest_live_question(target.conversation)
    if target.replaced_at is not None or (regenerate_id and (latest is None or latest.pk != target.pk)):
        return {}, None, Response(
            {"code": "conversation_changed", "message": STALE_MESSAGE, "retryable": False, "trace_id": trace_id},
            status=status.HTTP_409_CONFLICT)
    if regenerate_id:
        return {"regenerate_question": target}, target.content, None
    return {"edit_of": target}, None, None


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

        # Item 5 (SIGN-29): an edit or a regenerate names a question; it is checked before anything runs.
        replacement, regenerate_text, problem = _replacement(user, payload.validated_data, trace_id)
        if problem is not None:
            return problem
        if regenerate_text is not None:
            message = regenerate_text          # a regenerate answers the stored question, word for word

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
        # Item 5: an edit or a regenerate is part of what the key stands for. Added only when present, so an ordinary
        # request hashes exactly as before and keys stored before this change still replay.
        if payload.validated_data.get("regenerate_question"):
            idem_payload["r"] = str(payload.validated_data["regenerate_question"])
        if payload.validated_data.get("edit_of"):
            idem_payload["e"] = str(payload.validated_data["edit_of"])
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
                return self._replay(decision.execution_id, user, decision.outcome)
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
        #: Files sent explicitly with THIS message — the only ones linked to it (DEF-CC-008).
        explicit_attachments: list = []
        if attachment_ids:
            from apps.conversations.models import ConversationAttachment
            qs = ConversationAttachment.objects.filter(id__in=attachment_ids, user=user)
            if org:
                qs = qs.filter(Q(organization=org) | Q(organization__isnull=True))
            att_map = {str(a.id): a for a in qs}
            attachments = [att_map[str(aid)] for aid in attachment_ids if str(aid) in att_map]
            # Item 6 (SIGN-30): a file already in another conversation is neither read nor linked here.
            attachments = [a for a in attachments if a.conversation_id in (None, conversation.id)]
            qs.filter(conversation__isnull=True).update(conversation=conversation)
            explicit_attachments = list(attachments)
        elif conversation is not None:
            # Multi-turn continuity: inherit attachments from immediate prior turn
            from apps.conversations.models import ConversationAttachment
            recent_atts = list(ConversationAttachment.objects.filter(
                conversation=conversation, user=user,
                # Item 6 (SIGN-30, D2 a): only files sent with live questions - what the conversation shows; for an
                # edit, only up to the question being edited, since everything after it is being replaced.
                message__isnull=False, message__replaced_at__isnull=True,
                **({"message__seq__lte": replacement["edit_of"].seq} if replacement.get("edit_of") is not None else {}),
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
            run = None
            # DEF-CC-021: what this run shows the founder, kept so a same-key retry shows exactly the same.
            recorder = _OutcomeRecorder(conversation) if idempotency_key else None
            try:
                for event, data in (run := pipeline.run(message, owner=user,
                                                only_agents=only_agents, depth=depth, language=language,
                                                conversation=conversation,
                                                correlation_id=correlation_id,
                                                attachments=attachments,
                                                **replacement,
                                                link_attachments=explicit_attachments,
                                                idem_key=str(idempotency_key) if idempotency_key else None)):
                    if recorder is not None:
                        recorder.note(event, data)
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
                # Option A (SIGN-24): when the founder's browser has gone (Stop), the server closes this stream;
                # close the answer's run too, so the model stops writing now - not whenever Python tidies up.
                if run is not None:
                    try:
                        run.close()
                    except Exception:  # noqa: BLE001 - the key below must still be released
                        logger.exception("closing a stopped run failed")
                # Mark the key completed ONLY when the run finished cleanly, so a later
                # retry replays the stored answer instead of re-executing. A failure or a
                # client disconnect releases the key, leaving the request safely retryable.
                if idempotency_key:
                    if finished:
                        # Store the conversation id and what the run did (DEF-CC-021), so a replay says exactly
                        # that: the run's own message, its own status and verdict, the notices it showed.
                        idempotency_guard.complete(str(idempotency_key), str(conversation.id), idem_payload,
                                                   outcome=recorder.outcome())
                    else:
                        idempotency_guard.release(str(idempotency_key))

        response = StreamingHttpResponse(event_stream(), content_type="text/event-stream")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"  # disable proxy buffering so tokens arrive live
        if correlation_id:
            response["X-Request-ID"] = correlation_id
        return response

    def _replay(self, conversation_id, user, outcome=None) -> StreamingHttpResponse:
        """Replay a completed request without re-executing or re-charging. The owner is enforced, so one user cannot
        replay another's result.

        DEF-CC-021 (SIGN-18): the replay says exactly what the run said, never more. Only a run whose own `done` said
        `verified: true`, and which wrote its answer, is replayed with its text and `verified: true`. Every other run
        replays its notices (the block card, the out-of-tokens card, the error, the question) and its own status; never
        another turn's message. A record without an outcome says so.
        """
        from apps.conversations.models import Conversation, Message

        conv = Conversation.objects.filter(id=conversation_id, user=user).first()

        def not_recorded() -> Iterator[str]:
            yield sse("error", {"code": "replay_outcome_not_recorded", "message": REPLAY_NOT_RECORDED,
                                "retryable": False, "execution_id": str(conv.id)})
            yield sse("done", {"status": "failed", "verified": False, "replayed": True,
                               "execution_id": str(conv.id)})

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
            if not (isinstance(outcome, dict) and outcome.get("status")
                    and isinstance(outcome.get("notices"), list)):
                yield from not_recorded()
                return
            delivered = outcome["status"] == "done" and outcome.get("verified") is True
            answer = None
            if delivered:
                # Item 5: an answer since replaced by a regenerate or an edit is never brought back.
                answer = (Message.objects.filter(id=outcome.get("message_id"), conversation=conv,
                                                 role="assistant", replaced_at__isnull=True).first()
                          if outcome.get("message_id") else None)
                if answer is None or not answer.content:
                    yield from not_recorded()
                    return
                yield sse("token", {
                    "text": answer.content,
                    "provisional": False,
                    "verified": True,
                    "replayed": True,
                    "execution_id": str(conv.id),
                })
            for event, data in outcome["notices"]:
                yield sse(event, data)
            done = {"status": outcome["status"], "replayed": True, "execution_id": str(conv.id)}
            if "verified" in outcome:
                # Never more than the run said: only a delivered answer is replayed as verified.
                done["verified"] = delivered
            if delivered:
                done["citations"] = answer.citations or []
                if answer.as_of:
                    done["as_of"] = answer.as_of.date().isoformat()
            yield sse("done", done)

        response = StreamingHttpResponse(stream(), content_type="text/event-stream")
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        response["X-Idempotent-Replay"] = "true"
        return response

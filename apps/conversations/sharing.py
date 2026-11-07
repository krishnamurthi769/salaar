"""A whole conversation as a document, and as a link.

The export used to send only the last answer. A founder who spent twenty turns working out
whether to open a second counter does not want the final paragraph — they want the working:
the question they started with, what was ruled out, what it costs, and the plan. That is
what they send to a partner or take to a bank.

Two ways out:

- **A PDF of the whole thread**, printed through the same themed renderer as a single answer.
- **A read-only link**, so the other person can open it on their own Salaar and keep reading.
  The token is the whole credential: long, unguessable, revocable, and it grants no write.
"""
from __future__ import annotations

import logging

from django.http import HttpResponse
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.conversations.models import Conversation, ConversationShare

logger = logging.getLogger("salaar.share")

#: A conversation longer than this is not a document anyone reads; it is a data dump.
MAX_MESSAGES = 200


def _owned_conversation(request, pk) -> Conversation | None:
    return Conversation.objects.filter(pk=pk, user=request.user).first()


def transcript_markdown(conversation: Conversation) -> str:
    """The whole thread, as markdown the document renderer already understands.

    The user's turns become headings so the document has structure and a table of contents
    in the reader's head. The assistant's turns keep their markdown as written.
    """
    messages = list(
        conversation.messages.filter(role__in=["user", "assistant"])
        .order_by("seq")[:MAX_MESSAGES]
    )
    parts: list[str] = []
    turn = 0
    for message in messages:
        if message.role == "user":
            turn += 1
            parts.append(f"## {turn}. {message.content.strip()}")
        else:
            parts.append(message.content.strip())
    return "\n\n".join(parts)


class ConversationExportView(APIView):
    """POST /v1/conversations/{id}/export — the whole thread as a PDF."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        from apps.export import chromium
        from apps.export.document import render as render_reportlab
        from apps.export.html_doc import render as render_html
        from apps.export.themes import get as get_theme
        from apps.pipeline.language import SUPPORTED

        conversation = _owned_conversation(request, pk)
        if conversation is None:
            return Response({"code": "not_found", "message": "No such conversation."},
                            status=status.HTTP_404_NOT_FOUND)

        markdown = transcript_markdown(conversation)
        if not markdown.strip():
            return Response(
                {"code": "empty_conversation",
                 "message": "This conversation has nothing to export yet."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        language = request.data.get("language") or "en-IN"
        theme = get_theme(request.data.get("theme"))
        title = (request.data.get("title") or conversation.title or "Conversation").strip()[:120]
        safe = "".join(c for c in title if c.isalnum() or c in " -_").strip() or "conversation"

        fmt = (request.data.get("format") or request.query_params.get("format") or "pdf").lower()
        if fmt in ("md", "markdown"):
            response = HttpResponse(markdown, content_type="text/markdown; charset=utf-8")
            response["Content-Disposition"] = f'attachment; filename="{safe}.md"'
            return response

        if fmt == "json":
            messages_data = [
                {
                    "seq": m.seq,
                    "role": m.role,
                    "content": m.content,
                    "created_at": m.created_at.isoformat() if m.created_at else None,
                    "as_of": m.as_of.isoformat() if m.as_of else None,
                    "citations": m.citations or [],
                }
                for m in conversation.messages.order_by("seq")
            ]
            return Response({
                "id": str(conversation.id),
                "title": title,
                "created_at": conversation.created_at.isoformat() if conversation.created_at else None,
                "updated_at": conversation.updated_at.isoformat() if conversation.updated_at else None,
                "message_count": len(messages_data),
                "messages": messages_data,
            })

        try:
            html = render_html(
                title=title, markdown=markdown, theme=theme, language=language,
                as_of=timezone.localtime().strftime("%d %B %Y"),
                subject="Full conversation",
            )
            pdf = chromium.render(html)
            used = "chromium"
        except (chromium.BrowserUnavailable, chromium.RenderFailed):
            pdf = render_reportlab(
                title=title, markdown=markdown,
                language=SUPPORTED.get(language, SUPPORTED["en-IN"]).name)
            used = "reportlab"

        safe = "".join(c for c in title if c.isalnum() or c in " -_").strip() or "conversation"
        # A PDF is bytes, not a DRF-rendered object: `Response` would try to JSON-encode it.
        response = HttpResponse(pdf, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{safe}.pdf"'
        response["X-Salaar-Renderer"] = used
        response["X-Salaar-Theme"] = theme.id
        return response


class ConversationShareView(APIView):
    """POST to create a read-only link, GET to list the live ones, DELETE to revoke."""

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        conversation = _owned_conversation(request, pk)
        if conversation is None:
            return Response({"code": "not_found"}, status=status.HTTP_404_NOT_FOUND)
        return Response({"shares": [
            {"token": s.token, "label": s.label, "url": f"/s/{s.token}",
             "created_at": s.created_at.isoformat(), "views": s.view_count,
             "live": s.is_live}
            for s in conversation.shares.all()[:20]
        ]})

    def post(self, request, pk):
        conversation = _owned_conversation(request, pk)
        if conversation is None:
            return Response({"code": "not_found"}, status=status.HTTP_404_NOT_FOUND)

        if not conversation.messages.filter(role="assistant").exists():
            return Response(
                {"code": "nothing_to_share",
                 "message": "Ask something first — there is no answer to share yet."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        share = ConversationShare.objects.create(
            conversation=conversation,
            token=ConversationShare.new_token(),
            label=(request.data.get("label") or "").strip()[:120],
        )
        logger.info("conversation shared", extra={
            "event": "conversation_shared", "conversation_id": str(conversation.id),
            "share_id": str(share.id),
        })
        return Response(
            {"token": share.token, "url": f"/s/{share.token}",
             "created_at": share.created_at.isoformat()},
            status=status.HTTP_201_CREATED,
        )

    def delete(self, request, pk):
        conversation = _owned_conversation(request, pk)
        if conversation is None:
            return Response({"code": "not_found"}, status=status.HTTP_404_NOT_FOUND)
        token = request.data.get("token") or request.query_params.get("token")
        share = conversation.shares.filter(token=token, revoked_at__isnull=True).first()
        if share is None:
            return Response({"code": "not_found"}, status=status.HTTP_404_NOT_FOUND)
        share.revoked_at = timezone.now()
        share.save(update_fields=["revoked_at", "updated_at"])
        return Response({"status": "revoked"})


class SharedConversationView(APIView):
    """GET /v1/s/{token} — the read-only view. No account required.

    Deliberately narrow: it returns the transcript and nothing else. No owner, no email, no
    documents, no usage. A shared link shows the conversation and stops there.
    """

    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request, token):
        share = (ConversationShare.objects
                 .select_related("conversation")
                 .filter(token=token).first())
        if share is None or not share.is_live:
            return Response(
                {"code": "share_unavailable",
                 "message": "This link has been revoked or has expired."},
                status=status.HTTP_404_NOT_FOUND,
            )

        ConversationShare.objects.filter(pk=share.pk).update(
            view_count=share.view_count + 1, last_viewed_at=timezone.now())

        messages = share.conversation.messages.filter(
            role__in=["user", "assistant"]).order_by("seq")[:MAX_MESSAGES]

        return Response({
            "title": share.conversation.title,
            "created_at": share.conversation.created_at.isoformat(),
            "messages": [
                {"role": m.role, "content": m.content,
                 "created_at": m.created_at.isoformat()}
                for m in messages
            ],
        })

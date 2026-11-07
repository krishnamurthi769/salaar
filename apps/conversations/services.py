"""Conversation persistence.

Ordering is by a server-assigned `seq`, never by client arrival time, so a reloaded
conversation is always presented in the order it actually happened. `as_of` and
`citations` are stored on the assistant message, which is what makes a reloaded
answer still carry its freshness label instead of losing it.
"""
from __future__ import annotations

import logging

from django.db import transaction
from django.db.models import Max

from apps.conversations.models import Conversation, Message

logger = logging.getLogger("salaar.conversations")

TITLE_MAX = 200


def title_from(text: str) -> str:
    """A readable title from the opening message — no model call required."""
    cleaned = " ".join(text.split())
    if not cleaned:
        return "New conversation"
    return cleaned[:TITLE_MAX] + ("…" if len(cleaned) > TITLE_MAX else "")


def ensure_conversation(*, user, conversation_id=None, opening_message: str = "", organization=None) -> Conversation:
    """Return the caller's conversation, creating one if needed.

    A `conversation_id` belonging to somebody else is treated as absent rather than
    as an error — never leak the existence of another user's conversation.
    """
    from apps.organisations.models import default_organization_for

    if organization is None:
        organization = default_organization_for(user)

    if conversation_id:
        conversation = Conversation.objects.filter(id=conversation_id, user=user).first()
        if conversation is not None:
            if organization and conversation.organization_id is None:
                conversation.organization = organization
                conversation.save(update_fields=["organization"])
            return conversation
        logger.warning("unknown conversation id", extra={"event": "conversation_missing"})
    return Conversation.objects.create(user=user, organization=organization, title=title_from(opening_message))


@transaction.atomic
def append_message(*, conversation: Conversation, role: str, content: str, **extra) -> Message:
    """Append a message with the next sequence number, inside a transaction.

    The transaction plus `select_for_update` on the conversation row is what keeps
    `seq` gap-free and duplicate-free under concurrent writes.
    """
    Conversation.objects.select_for_update().filter(pk=conversation.pk).first()
    last = Message.objects.filter(conversation=conversation).aggregate(seq=Max("seq"))["seq"]
    message = Message.objects.create(
        conversation=conversation,
        role=role,
        content=content,
        seq=(last or 0) + 1,
        tokens_in=int(extra.get("tokens_in", 0) or 0),
        tokens_out=int(extra.get("tokens_out", 0) or 0),
        as_of=extra.get("as_of"),
        citations=extra.get("citations") or [],
    )
    if conversation.title == "New conversation" and role == Message.Role.USER:
        conversation.title = title_from(content)
        conversation.save(update_fields=["title", "updated_at"])
    return message


def history(conversation: Conversation, *, limit: int = 200) -> list[Message]:
    """Messages in the order they happened. Never re-sorted by the client."""
    return list(conversation.messages.order_by("seq")[:limit])

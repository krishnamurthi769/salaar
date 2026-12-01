"""Conversations and messages.

Ordering is by a server-assigned `seq`, never by client arrival time, so a
reloaded conversation is always presented in the order it actually happened.
`as_of` carries the freshness label for time-sensitive answers.
"""
from django.conf import settings
from django.db import models
import uuid

from apps.core.models import TimeStampedModel
from apps.core.owned import OwnedManager


class Conversation(TimeStampedModel):

    #: The tenant boundary. Every read filters on this — see apps/organisations.
    organization = models.ForeignKey(
        "organisations.Organization", on_delete=models.CASCADE,
        related_name="+", null=True, blank=True, db_index=True,
    )
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="conversations")
    title = models.CharField(max_length=200, default="New conversation")
    pinned = models.BooleanField(default=False)
    folder = models.CharField(max_length=100, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    #: DEF-001: endpoints read a conversation only through `objects.owned_by(user)`.
    objects = OwnedManager("user")

    class Meta:
        db_table = "conversations_conversation"
        ordering = ("-pinned", "-created_at")
        indexes = [models.Index(fields=["user", "-created_at"])]

    def __str__(self) -> str:
        return f"{self.title} ({self.user_id})"


class MessageQuerySet(models.QuerySet):
    def live(self):
        """The messages the founder and the model read: never one an edit or a regenerate replaced (item 5)."""
        return self.filter(replaced_at__isnull=True)


class Message(TimeStampedModel):
    class Role(models.TextChoices):
        USER = "user", "User"
        ASSISTANT = "assistant", "Assistant"
        SYSTEM = "system", "System"
        TOOL = "tool", "Tool"

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    role = models.CharField(max_length=12, choices=Role.choices)
    content = models.TextField()
    seq = models.PositiveIntegerField(help_text="Server-assigned order within the conversation.")
    tokens_in = models.PositiveIntegerField(default=0)
    tokens_out = models.PositiveIntegerField(default=0)
    as_of = models.DateTimeField(null=True, blank=True,
                                 help_text="Freshness label for time-sensitive answers.")
    citations = models.JSONField(default=list, blank=True)
    #: Item 5 (SIGN-29): when an edit or a regenerate replaced this message. Kept, never shown, never sent to the model.
    replaced_at = models.DateTimeField(null=True, blank=True)
    #: For an edited question: the question it replaced.
    replaces = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="replaced_by")

    objects = MessageQuerySet.as_manager()

    class Meta:
        db_table = "conversations_message"
        ordering = ("conversation", "seq")
        constraints = [
            models.UniqueConstraint(fields=["conversation", "seq"], name="unique_message_seq"),
        ]

    def __str__(self) -> str:
        return f"#{self.seq} {self.role}"


class ConversationShare(TimeStampedModel):
    """A read-only link to a whole conversation.

    A founder needs to send what they worked out to a partner, a bank or a CA. A PDF is one
    way; a link is better when the other person is also on Salaar, because they can keep
    asking. The token is the whole credential, so it must be long, unguessable and
    revocable — and a share never grants the right to write.
    """

    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="shares")
    #: 32 bytes of urandom, url-safe. Guessing one is not a realistic attack.
    token = models.CharField(max_length=64, unique=True, db_index=True)
    #: Who it was made for, so the owner can tell two links apart later.
    label = models.CharField(max_length=120, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    view_count = models.PositiveIntegerField(default=0)
    last_viewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "conversations_share"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["conversation", "-created_at"])]

    @staticmethod
    def new_token() -> str:
        import secrets

        return secrets.token_urlsafe(32)

    @property
    def is_live(self) -> bool:
        from django.utils import timezone

        if self.revoked_at is not None:
            return False
        return self.expires_at is None or self.expires_at > timezone.now()

    def __str__(self) -> str:
        return f"share {self.token[:8]}… of {self.conversation_id}"


class ConversationAttachment(TimeStampedModel):
    """Temporary conversation attachment, segregated from the Knowledge Centre.

    Supports images (PNG, JPG, JPEG, WEBP) and documents (PDF, DOCX, XLSX, etc.).
    Preserves provenance, strict tenant boundary, and thumbnail data for instant chat rendering.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "organisations.Organization", on_delete=models.CASCADE,
        related_name="+", null=True, blank=True, db_index=True,
    )
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name="attachments")
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE,
                                     related_name="attachments", null=True, blank=True)
    message = models.ForeignKey(Message, on_delete=models.SET_NULL,
                                related_name="attachments", null=True, blank=True)

    file = models.FileField(upload_to="attachments/%Y/%m/%d/", max_length=500)
    filename = models.CharField(max_length=255)
    content_type = models.CharField(max_length=100)
    file_size = models.PositiveIntegerField()

    is_image = models.BooleanField(default=False)
    image_width = models.PositiveIntegerField(null=True, blank=True)
    image_height = models.PositiveIntegerField(null=True, blank=True)

    thumbnail_data_uri = models.TextField(blank=True)
    extracted_text = models.TextField(blank=True)
    #: Format-aware extraction with structured provenance (page/slide/sheet/cell/section),
    #: so a citation can point back to where in the file a claim came from. A list of
    #: Segment dicts (see apps/knowledge/segments.py). Empty for images and legacy rows.
    segments = models.JSONField(default=list, blank=True)
    #: DEF-CC-051 (SIGN-46): where the founder put this file among the files sent with one question (1, 2, ...), so a
    #: reload lists them in the order they were picked, not the order their uploads finished. 0 for older rows.
    position = models.PositiveSmallIntegerField(default=0)

    #: DEF-001: endpoints read an attachment only through `objects.owned_by(user)`.
    objects = OwnedManager("user")

    class Meta:
        db_table = "conversations_attachment"
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=["user", "-created_at"]),
            models.Index(fields=["conversation", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.filename} ({self.content_type}, {self.file_size}B)"


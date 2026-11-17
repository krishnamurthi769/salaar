from rest_framework import serializers

from apps.conversations.models import Conversation, ConversationAttachment, Message


class ConversationAttachmentSerializer(serializers.ModelSerializer):
    #: DEF-CC-039: how much of a document has readable text, so the chip can warn at upload.
    #: None for images.
    pages = serializers.SerializerMethodField()
    readable_pages = serializers.SerializerMethodField()

    class Meta:
        model = ConversationAttachment
        fields = (
            "id", "filename", "content_type", "file_size",
            "is_image", "image_width", "image_height",
            "thumbnail_data_uri", "segments", "pages", "readable_pages", "created_at",
        )
        read_only_fields = fields

    @staticmethod
    def _readability(obj):
        if obj.is_image:
            return None, None
        from apps.pipeline.context import attachment_readability

        return attachment_readability(obj)

    def get_pages(self, obj):
        return self._readability(obj)[1]

    def get_readable_pages(self, obj):
        return self._readability(obj)[0]


class MessageSerializer(serializers.ModelSerializer):
    #: Presentation-only association of this answer's claims to its citations (Phase 5).
    #: Computed from the stored content + citations, so conversation restoration shows
    #: claim-level evidence without re-running anything. It is NOT verification.
    claim_evidence = serializers.SerializerMethodField()

    class Meta:
        model = Message
        fields = ("id", "role", "content", "seq", "tokens_in", "tokens_out",
                  "as_of", "citations", "claim_evidence", "created_at")
        read_only_fields = ("id", "role", "content", "seq", "tokens_in", "tokens_out",
                            "as_of", "citations", "created_at")

    def get_claim_evidence(self, obj):
        # Only assistant answers that actually carry citations get an association.
        if obj.role != Message.Role.ASSISTANT or not obj.citations:
            return []
        from apps.knowledge.claim_evidence import associate

        return associate(obj.content, obj.citations)


class ConversationSerializer(serializers.ModelSerializer):
    message_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Conversation
        fields = ("id", "title", "pinned", "folder", "message_count", "created_at",
                  "updated_at")
        read_only_fields = ("id", "message_count", "created_at", "updated_at")


class ConversationUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = Conversation
        fields = ("title", "pinned", "folder")


class ConversationDetailSerializer(ConversationSerializer):
    messages = MessageSerializer(many=True, read_only=True)

    class Meta(ConversationSerializer.Meta):
        fields = (*ConversationSerializer.Meta.fields, "messages")


class ChatRequestSerializer(serializers.Serializer):
    #: Optional. Naming specialists overrides the planner, for when you know who you
    #: want rather than describing the task and letting it decide.
    agents = serializers.ListField(
        child=serializers.CharField(max_length=32), required=False, allow_empty=True)

    #: quick | standard | deep | risks. Chosen from the refinements offered with an answer.
    depth = serializers.ChoiceField(
        choices=["quick", "standard", "deep", "risks"], required=False, allow_null=True)

    #: A language code, or "auto" to follow the script of the message.
    language = serializers.CharField(max_length=12, required=False, allow_null=True)

    message = serializers.CharField(max_length=6000)
    conversation_id = serializers.UUIDField(required=False, allow_null=True)
    attachment_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, default=list
    )

    def validate_message(self, value: str) -> str:
        if not value.strip():
            raise serializers.ValidationError("A non-empty message is required.")
        return value

from rest_framework import serializers

from apps.conversations.models import Conversation, ConversationAttachment, Message


class ConversationAttachmentSerializer(serializers.ModelSerializer):
    #: DEF-CC-039: how much of a document has readable text, so the chip can warn at upload.
    #: None for images.
    pages = serializers.SerializerMethodField()
    readable_pages = serializers.SerializerMethodField()
    #: DEF-CC-036 part 3.4 (SIGN-19): the document's share of the main reply of each answer that uses it, and whether
    #: it is longer than one answer ever carries (retrieval caps it). None for images.
    tokens_per_answer = serializers.SerializerMethodField()
    tokens_per_answer_capped = serializers.SerializerMethodField()
    #: KEEP-FILE-01 (SIGN-31): whether this file is kept in the owner's Documents.
    kept = serializers.SerializerMethodField()

    def get_kept(self, obj):
        from apps.knowledge.knowledge_ingestion import keep_state

        return keep_state(obj)

    class Meta:
        model = ConversationAttachment
        fields = (
            "id", "filename", "content_type", "file_size",
            "is_image", "image_width", "image_height",
            "thumbnail_data_uri", "segments", "pages", "readable_pages",
            "tokens_per_answer", "tokens_per_answer_capped", "kept", "created_at",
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

    def _per_answer(self, obj):
        """What one answer carries from this document: the excerpts the pipeline's own retrieval selects (its excerpt
        count and word budget), formatted as the main reply formats them, sized by the script-aware estimator."""
        cache = self.__dict__.setdefault("_per_answer_cache", {})
        if obj.pk in cache:
            return cache[obj.pk]
        result = (None, None)
        if not obj.is_image:
            from django.conf import settings

            from apps.knowledge import attachment_retrieval
            from apps.llm.usage import estimate_tokens
            from apps.pipeline.context import build_context_block

            evidence = attachment_retrieval.retrieve_attachment_segments(
                [obj], "", top_k=settings.KNOWLEDGE_TOP_K * 2)
            segments = [seg.get("text") or "" for seg in (obj.segments or [])] or [obj.extracted_text or ""]
            total_words = sum(len(text.split()) for text in segments)
            used_words = sum(len(ev.text.split()) for ev in evidence)
            tokens = estimate_tokens(build_context_block(evidence)) if evidence else 0
            result = (tokens, used_words < total_words)
        cache[obj.pk] = result
        return result

    def get_tokens_per_answer(self, obj):
        return self._per_answer(obj)[0]

    def get_tokens_per_answer_capped(self, obj):
        return self._per_answer(obj)[1]



class MessageSerializer(serializers.ModelSerializer):
    #: Presentation-only association of this answer's claims to its citations (Phase 5).
    #: Computed from the stored content + citations, so conversation restoration shows
    #: claim-level evidence without re-running anything. It is NOT verification.
    claim_evidence = serializers.SerializerMethodField()
    #: Item 5 (SIGN-29, D3): an edited question says so.
    edited = serializers.SerializerMethodField()
    #: DEF-CC-008: the files sent with this message, so a restored thread shows them on the
    #: turn they belong to. Metadata and the image thumbnail only — never the file itself.
    attachments = serializers.SerializerMethodField()

    class Meta:
        model = Message
        fields = ("id", "role", "content", "seq", "tokens_in", "tokens_out",
                  "as_of", "citations", "claim_evidence", "edited", "attachments", "created_at")
        read_only_fields = ("id", "role", "content", "seq", "tokens_in", "tokens_out",
                            "as_of", "citations", "created_at")

    def get_attachments(self, obj):
        if obj.role != Message.Role.USER:
            return []
        from apps.knowledge.knowledge_ingestion import keep_state
        from apps.pipeline.context import attachment_readability
        # Ordered by upload time so the chips read in the order the person picked them.
        return [
            {
                "id": str(a.id),
                "filename": a.filename,
                "content_type": a.content_type,
                "file_size": a.file_size,
                "is_image": a.is_image,
                "thumbnail_data_uri": a.thumbnail_data_uri if a.is_image else "",
                "kept": keep_state(a),   # KEEP-FILE-01
                # DEF-CC-050 (SIGN-35): only a document with readable text can be kept; the keep endpoint refuses the rest.
                "keepable": (not a.is_image) and attachment_readability(a)[0] > 0,
            }
            # DEF-CC-051: the order the founder picked them in; older rows (position 0) keep upload order.
            for a in sorted(obj.attachments.all(), key=lambda a: (a.position, a.created_at))
        ]

    def get_edited(self, obj) -> bool:
        return obj.replaces_id is not None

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
    #: Item 5 (SIGN-29): only live messages; a replaced one is never shown again.
    messages = serializers.SerializerMethodField()

    class Meta(ConversationSerializer.Meta):
        fields = (*ConversationSerializer.Meta.fields, "messages")

    def get_messages(self, obj):
        live = [m for m in obj.messages.all() if m.replaced_at is None]
        return MessageSerializer(live, many=True, context=self.context).data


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
    #: Item 5 (SIGN-29): answer this conversation's latest question again, in place of its answer.
    regenerate_question = serializers.UUIDField(required=False, allow_null=True)
    #: Item 5 (SIGN-29): replace this question, and everything after it, with `message`.
    edit_of = serializers.UUIDField(required=False, allow_null=True)

    def validate_message(self, value: str) -> str:
        if not value.strip():
            raise serializers.ValidationError("A non-empty message is required.")
        return value

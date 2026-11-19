from rest_framework import serializers

from apps.knowledge.models import Chunk, Document, KnowledgeSource


class ChunkSerializer(serializers.ModelSerializer):
    class Meta:
        model = Chunk
        fields = ("id", "ordinal", "text", "source_ref", "access_scope", "created_at")
        read_only_fields = fields


class DocumentSerializer(serializers.ModelSerializer):
    chunk_count = serializers.IntegerField(read_only=True)
    #: KEEP-FILE-01 (SIGN-31, D4): kept from a Command Centre chat.
    from_chat = serializers.SerializerMethodField()

    def get_from_chat(self, obj) -> bool:
        return obj.source_attachment_id is not None

    class Meta:
        model = Document
        fields = (
            "id", "title", "collection", "source", "source_date", "version",
            "sensitivity", "status", "chunk_count", "failure_reason", "created_at", "from_chat",
        )
        read_only_fields = ("id", "status", "chunk_count", "failure_reason",
                            "created_at", "version")


class DocumentUploadSerializer(serializers.Serializer):
    """Either a file, or inline text — the ingestion pipeline is the same."""

    file = serializers.FileField(required=False)
    title = serializers.CharField(required=False, allow_blank=True, max_length=300)
    collection = serializers.ChoiceField(
        choices=Document.Collection.choices, required=False, default=Document.Collection.GENERAL
    )
    text = serializers.CharField(required=False, allow_blank=True)
    source = serializers.CharField(required=False, allow_blank=True, max_length=500)
    source_date = serializers.DateTimeField(required=False)
    sensitivity = serializers.ChoiceField(
        choices=Document.Sensitivity.choices, required=False,
        default=Document.Sensitivity.COMPANY_PRIVATE,
    )

    def validate(self, attrs):
        if not attrs.get("file") and not attrs.get("text"):
            raise serializers.ValidationError("Provide either a 'file' or 'text'.")
        return attrs


class SearchSerializer(serializers.Serializer):
    query = serializers.CharField(max_length=1000)
    top_k = serializers.IntegerField(required=False, min_value=1, max_value=20, default=5)


class KnowledgeSourceSerializer(serializers.ModelSerializer):
    """A connector. `config` can hold a URL and headers, so it is never returned to
    a non-staff caller — the list shows what a source *is* and how it behaved, not
    how it is wired."""

    # Connecting a source is an upsert, so the model's unique constraint must not be
    # enforced as a field validator here — reconnecting a name should update it.
    name = serializers.CharField(max_length=100, validators=[])

    class Meta:
        model = KnowledgeSource
        fields = ("name", "kind", "url", "config", "enabled", "visibility",
                  "access_scope", "last_status", "last_run_at", "last_documents",
                  "last_error")
        read_only_fields = ("last_status", "last_run_at", "last_documents", "last_error")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get("request")
        if not (request and request.user and request.user.is_staff):
            data.pop("config", None)
            data.pop("url", None)
        return data

    def validate(self, attrs):
        kind = attrs.get("kind", getattr(self.instance, "kind", None))
        url = attrs.get("url", getattr(self.instance, "url", ""))
        config = attrs.get("config", getattr(self.instance, "config", {})) or {}

        if kind in (KnowledgeSource.Kind.RSS, KnowledgeSource.Kind.JSON_API) and not url:
            raise serializers.ValidationError({"url": "A feed or API source needs a URL."})
        if kind == KnowledgeSource.Kind.FILE_DROP and not config.get("directory"):
            raise serializers.ValidationError(
                {"config": "A file source needs a 'directory' in its config."}
            )
        if url and not url.startswith(("http://", "https://")):
            raise serializers.ValidationError(
                {"url": "The URL must start with http:// or https://."}
            )
        return attrs

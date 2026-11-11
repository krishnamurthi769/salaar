"""Documents, chunks, and the configured live sources.

Two ideas in here carry weight:

  * **A document has a visibility.** An ecosystem source is shared with every
    account; an upload is private to one. Retrieval authorises on both, in the query.
  * **A document has a content hash.** Re-ingesting a source that has not changed is
    wasted work, so the hash is what the refresh compares.
"""
from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel
from apps.knowledge.fields import VectorField


class Document(TimeStampedModel):

    #: The tenant boundary. Every read filters on this — see apps/organisations.
    organization = models.ForeignKey(
        "organisations.Organization", on_delete=models.CASCADE,
        related_name="+", null=True, blank=True, db_index=True,
    )
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        INDEXED = "indexed", "Indexed"          # == READY; the only retrievable state
        FAILED = "failed", "Failed"
        # Kept for history, excluded from retrieval.
        SUPERSEDED = "superseded", "Superseded"
        # --- Unified Knowledge: granular lifecycle stages (all pre-INDEXED, not retrievable).
        UPLOADED = "uploaded", "Uploaded"
        VALIDATING = "validating", "Validating"
        EXTRACTING = "extracting", "Extracting"
        SEGMENTING = "segmenting", "Segmenting"
        EMBEDDING = "embedding", "Embedding"
        INDEXING = "indexing", "Indexing"
        PARTIALLY_READY = "partially_ready", "Partially ready"
        DELETION_PENDING = "deletion_pending", "Deletion pending"
        DELETED = "deleted", "Deleted"

    class IngestionMode(models.TextChoices):
        CONVERSATION_ONLY = "conversation_only", "Use in this conversation"
        KNOWLEDGE_BASE = "knowledge_base", "Save to Knowledge Base"
        CONVERSATION_AND_KNOWLEDGE_BASE = "conversation_and_knowledge_base", "Use and save"

    class Sensitivity(models.TextChoices):
        PUBLIC = "public", "Public"
        COMPANY_PRIVATE = "company_private", "Company private"
        CONFIDENTIAL = "confidential", "Confidential"

    class Visibility(models.TextChoices):
        """Who may retrieve it.

        `PRIVATE` is a user's own upload. `SHARED` is the ecosystem corpus: written
        only by a source refresh or an administrator, never by a user's upload path.
        """

        PRIVATE = "private", "Private to the owner"
        SHARED = "shared", "Shared with every account"

    class Collection(models.TextChoices):
        GENERAL = "general", "General"
        STRATEGY = "strategy", "Business Strategy"
        FINANCE = "finance", "Finance"
        LEGAL = "legal", "Legal and Compliance"
        MARKETING = "marketing", "Marketing"
        PRODUCT = "product", "Product"
        OPERATIONS = "operations", "Operations"
        RESEARCH = "research", "Research"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                              related_name="documents")
    title = models.CharField(max_length=300)
    collection = models.CharField(
        max_length=32, choices=Collection.choices, default=Collection.GENERAL, db_index=True
    )
    source = models.CharField(max_length=500, blank=True)
    source_name = models.CharField(max_length=100, blank=True, db_index=True,
                                   help_text="The configured source this came from.")
    external_id = models.CharField(max_length=300, blank=True,
                                   help_text="The identifier the source uses for this item.")
    content_hash = models.CharField(max_length=64, blank=True,
                                    help_text="sha256 of the ingested text, for change detection.")
    storage_key = models.CharField(max_length=500, blank=True,
                                   help_text="Object-store key for the original file.")
    source_date = models.DateTimeField(null=True, blank=True,
                                       help_text="When the source content was published.")
    version = models.PositiveIntegerField(default=1)
    sensitivity = models.CharField(max_length=20, choices=Sensitivity.choices,
                                   default=Sensitivity.COMPANY_PRIVATE)
    visibility = models.CharField(max_length=10, choices=Visibility.choices,
                                  default=Visibility.PRIVATE)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    #: The cleaned body, held between "uploaded" and "indexed". Embedding a 50-page PDF is
    #: a hundred network calls; doing that inside the upload request means the request
    #: times out at any gateway and the document is lost. It is cleared once indexed.
    pending_text = models.TextField(blank=True, default="")
    #: Why indexing failed, in words the person can act on. Empty when it did not.
    failure_reason = models.CharField(max_length=300, blank=True, default="")
    superseded_by = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="supersedes")
    # --- Unified Knowledge: how this document entered the Knowledge Base, and from where.
    ingestion_mode = models.CharField(
        max_length=40, choices=IngestionMode.choices, blank=True, default="",
        help_text="Consent mode the user chose when this was persisted.")
    #: Set when a persistent document was promoted from a Command Centre conversation
    #: attachment; null for Document-Tab uploads and source-refresh documents.
    source_attachment = models.ForeignKey(
        "conversations.ConversationAttachment", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="knowledge_documents")
    #: All conversation attachments that promoted or reference this persistent knowledge document.
    source_attachments = models.ManyToManyField(
        "conversations.ConversationAttachment",
        blank=True,
        related_name="persisted_knowledge_documents",
        help_text="All conversation attachments that promoted or reference this knowledge document.",
    )

    class Meta:
        db_table = "knowledge_document"
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=["owner", "status"]),
            models.Index(fields=["source_name", "external_id"]),
            models.Index(fields=["visibility", "status"]),
        ]

    def __str__(self) -> str:
        return f"{self.title} v{self.version}"

    @property
    def is_retrievable(self) -> bool:
        return self.status == self.Status.INDEXED


class Chunk(TimeStampedModel):
    """A retrievable passage. Authorization metadata lives here as well as on the
    document, so a query can filter without a join it might forget to write."""

    document = models.ForeignKey(Document, on_delete=models.CASCADE, related_name="chunks")
    ordinal = models.PositiveIntegerField(default=0)
    text = models.TextField()
    source_ref = models.CharField(max_length=300, blank=True)
    access_scope = models.CharField(max_length=64, default="company_private")
    ttl = models.DateTimeField(null=True, blank=True, help_text="Expiry for cached retrieval.")
    embedding = VectorField(dimensions=settings.EMBEDDING_DIMENSIONS, null=True, blank=True)
    #: Unified Knowledge: structured provenance mirroring a Phase 2/3 Segment
    #: (page/slide/sheet/cell_range/row/section/method/confidence/label). Empty for legacy
    #: chunks and plain-text ingestion; populated when a chunk is indexed from a segment.
    provenance = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = "knowledge_chunk"
        ordering = ("document", "ordinal")
        indexes = [models.Index(fields=["document", "ordinal"])]

    def __str__(self) -> str:
        return f"{self.document_id}#{self.ordinal}"


class KnowledgeSource(TimeStampedModel):
    """A configured upstream. Configuration is data, so adding an authorised source
    is a settings change or an admin edit — not a deployment."""

    #: The tenant boundary. Every read filters on this — see apps/organisations.
    organization = models.ForeignKey(
        "organisations.Organization", on_delete=models.CASCADE,
        related_name="+", null=True, blank=True, db_index=True,
    )

    class Kind(models.TextChoices):
        RSS = "rss", "RSS or Atom feed"
        JSON_API = "json_api", "JSON API"
        FILE_DROP = "file_drop", "Directory of files"

    class Status(models.TextChoices):
        NEVER = "never", "Never run"
        OK = "ok", "OK"
        FAILED = "failed", "Failed"
        DISABLED = "disabled", "Disabled"

    name = models.CharField(max_length=100, unique=True)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    url = models.CharField(max_length=1000, blank=True)
    config = models.JSONField(default=dict, blank=True,
                              help_text="Adapter options: item limit, field mapping, headers.")
    enabled = models.BooleanField(default=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                              on_delete=models.SET_NULL, related_name="knowledge_sources",
                              help_text="Whose corpus this populates.")
    sensitivity = models.CharField(max_length=20, choices=Document.Sensitivity.choices,
                                   default=Document.Sensitivity.PUBLIC)
    access_scope = models.CharField(max_length=64, default="public")
    visibility = models.CharField(max_length=10, choices=Document.Visibility.choices,
                                  default=Document.Visibility.SHARED)
    state = models.JSONField(default=dict, blank=True,
                             help_text="Conditional-request state: etag, last-modified, hashes.")
    last_run_at = models.DateTimeField(null=True, blank=True)
    last_status = models.CharField(max_length=16, choices=Status.choices, default=Status.NEVER)
    last_error = models.CharField(max_length=300, blank=True)
    last_documents = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "knowledge_source"
        ordering = ("name",)

    def __str__(self) -> str:
        return f"{self.name} ({self.kind})"

    @property
    def is_live(self) -> bool:
        return self.enabled and self.last_status != self.Status.DISABLED

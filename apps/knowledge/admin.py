from django.contrib import admin

from apps.knowledge.models import Chunk, Document, KnowledgeSource


class ChunkInline(admin.TabularInline):
    model = Chunk
    extra = 0
    fields = ("ordinal", "source_ref", "access_scope", "ttl")


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = ("title", "owner", "status", "sensitivity", "source_date", "version")
    list_filter = ("status", "sensitivity")
    search_fields = ("title", "owner__email")
    inlines = [ChunkInline]


@admin.register(KnowledgeSource)
class KnowledgeSourceAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "enabled", "visibility", "last_status",
                    "last_documents", "last_run_at")
    list_filter = ("kind", "enabled", "last_status", "visibility")
    search_fields = ("name", "url")
    readonly_fields = ("state", "last_run_at", "last_status", "last_error", "last_documents")
    actions = ["refresh_now"]

    @admin.action(description="Refresh the selected sources now")
    def refresh_now(self, request, queryset):
        from apps.knowledge.sources import refresh_source

        created = updated = 0
        for source in queryset:
            summary = refresh_source(source)
            created += summary["created"]
            updated += summary["updated"]
        self.message_user(request, f"{created} created, {updated} updated.")

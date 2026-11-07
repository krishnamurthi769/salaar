from django.contrib import admin

from apps.ops.models import AuditLog, Evaluation


@admin.register(Evaluation)
class EvaluationAdmin(admin.ModelAdmin):
    list_display = ("metric", "score", "dataset_version", "run", "created_at")
    list_filter = ("metric",)


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("action", "actor", "target", "correlation_id", "created_at")
    list_filter = ("action",)
    search_fields = ("action", "target", "correlation_id", "actor__email")

    def has_change_permission(self, request, obj=None):
        return False

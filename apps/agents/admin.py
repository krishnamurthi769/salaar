from django.contrib import admin

from apps.agents.models import AgentRun, AgentStep, ToolCall
from apps.agents.models_agent import Agent


class AgentStepInline(admin.TabularInline):
    model = AgentStep
    extra = 0


@admin.register(AgentRun)
class AgentRunAdmin(admin.ModelAdmin):
    list_display = ("id", "message", "status", "cost_tokens", "duration_ms", "created_at")
    list_filter = ("status",)
    search_fields = ("trace_id",)
    inlines = [AgentStepInline]


@admin.register(ToolCall)
class ToolCallAdmin(admin.ModelAdmin):
    list_display = ("tool", "run", "status", "latency_ms", "created_at")
    list_filter = ("tool", "status")


@admin.register(Agent)
class AgentAdmin(admin.ModelAdmin):
    list_display = ("name", "role", "motif", "status", "worker", "is_default", "owner")
    list_filter = ("motif", "status", "is_default")
    search_fields = ("name", "role", "purpose")
    readonly_fields = ("status", "activity", "created_at", "updated_at")

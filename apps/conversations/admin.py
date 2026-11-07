from django.contrib import admin

from apps.conversations.models import Conversation, Message


class MessageInline(admin.TabularInline):
    model = Message
    extra = 0
    ordering = ("seq",)


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "pinned", "folder", "created_at")
    list_filter = ("pinned",)
    search_fields = ("title", "user__email")
    inlines = [MessageInline]

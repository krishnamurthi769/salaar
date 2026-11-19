from django.urls import path

from apps.conversations.sharing import (
    ConversationExportView,
    ConversationShareView,
    SharedConversationView,
)
from apps.conversations.views import (
    ConversationAgentActivityView,
    ConversationAttachmentDetailView,
    ConversationAttachmentFileView,
    ConversationAttachmentKeepView,
    ConversationAttachmentUploadView,
    ConversationDetailView,
    ConversationListView,
)

urlpatterns = [
    path("conversations", ConversationListView.as_view(), name="conversation-list"),
    path("conversations/<uuid:pk>", ConversationDetailView.as_view(), name="conversation-detail"),
    path("conversations/<uuid:pk>/agent-activity", ConversationAgentActivityView.as_view(),
         name="conversation-agent-activity"),
    path("attachments", ConversationAttachmentUploadView.as_view(), name="attachment-upload"),
    path("attachments/<uuid:pk>", ConversationAttachmentDetailView.as_view(), name="attachment-detail"),
    path("attachments/<uuid:pk>/file", ConversationAttachmentFileView.as_view(), name="attachment-file"),
    path("attachments/<uuid:pk>/keep", ConversationAttachmentKeepView.as_view(), name="attachment-keep"),
    # the whole thread, as a document and as a link
    path("conversations/<uuid:pk>/export", ConversationExportView.as_view(),
         name="conversation-export"),
    path("conversations/<uuid:pk>/share", ConversationShareView.as_view(),
         name="conversation-share"),
    # public, read-only, no account needed
    path("s/<str:token>", SharedConversationView.as_view(), name="shared-conversation"),
]

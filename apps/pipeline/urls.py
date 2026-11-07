from django.urls import path

from apps.pipeline.views import ChatView

urlpatterns = [
    path("chat", ChatView.as_view(), name="chat"),
]

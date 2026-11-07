from django.urls import path

from apps.core.views import HealthView, ReadyView

urlpatterns = [
    path("health", HealthView.as_view(), name="health"),
    path("live", HealthView.as_view(), name="live"),
    path("ready", ReadyView.as_view(), name="ready"),
]

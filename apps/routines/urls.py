from django.urls import path

from apps.routines.views import RoutineView

urlpatterns = [path("routines", RoutineView.as_view(), name="routine")]

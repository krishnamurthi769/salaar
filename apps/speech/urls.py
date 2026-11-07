from django.urls import path

from apps.speech.speak_view import SpeakView
from apps.speech.views import TranscribeView

urlpatterns = [
    path("transcribe", TranscribeView.as_view(), name="transcribe"),
    path("speak", SpeakView.as_view(), name="speak"),
]

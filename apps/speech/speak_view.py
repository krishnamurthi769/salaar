"""POST /v1/speak — an answer, read aloud."""
from __future__ import annotations

from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.llm.errors import ProviderUnavailable
from apps.pipeline.language import SUPPORTED
from apps.speech.speak import SpeechError, synthesize

MAX_CHARS = 12000


class SpeakView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        text = (request.data.get("text") or "").strip()
        if not text:
            return Response(
                {"code": "no_text", "message": "Send the text to read as 'text'.",
                 "retryable": False, "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(text) > MAX_CHARS:
            return Response(
                {"code": "text_too_long",
                 "message": f"That answer is too long to read aloud (over {MAX_CHARS} "
                            f"characters). Ask for a shorter version.",
                 "retryable": False, "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        language = request.data.get("language") or "en-IN"
        if language not in SUPPORTED:
            language = "en-IN"

        try:
            audio = synthesize(text=text, language=language)
        except ProviderUnavailable as exc:
            return Response(
                {"code": "speech_not_configured", "message": str(exc), "retryable": False,
                 "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except SpeechError as exc:
            return Response(
                {"code": "speech_failed", "message": str(exc), "retryable": True,
                 "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response({"audio": audio, "format": "base64/wav", "language": language})

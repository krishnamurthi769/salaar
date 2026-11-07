"""POST /v1/transcribe — audio in, text out."""
from __future__ import annotations

from rest_framework import status
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.llm.errors import ProviderUnavailable
from apps.speech.transcribe import TranscriptionError, transcribe


class TranscribeView(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):
        upload = request.FILES.get("audio") or request.FILES.get("file")
        if upload is None:
            return Response(
                {"code": "no_audio", "message": "Send the recording as 'audio'.",
                 "retryable": False, "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            result = transcribe(
                data=upload.read(),
                filename=upload.name,
                content_type=upload.content_type,
                language=request.data.get("language"),
            )
        except ProviderUnavailable as exc:
            return Response(
                {"code": "speech_not_configured", "message": str(exc), "retryable": False,
                 "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except TranscriptionError as exc:
            return Response(
                {"code": "transcription_failed", "message": str(exc), "retryable": True,
                 "trace_id": getattr(request, "correlation_id", None)},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        return Response({"text": result.text, "language": result.language})

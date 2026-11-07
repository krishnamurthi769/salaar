"""Speech to text, through a provider we can point anywhere.

The audio never touches disk: it is read from the request, forwarded, and dropped. A
voice note is the most personal thing a person can send, so it is not retained.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx
from django.conf import settings

from apps.llm.errors import ProviderUnavailable
from apps.llm.providers.http import translate_http_error

logger = logging.getLogger("salaar.speech")


class TranscriptionError(RuntimeError):
    """Speech could not be turned into text. Carries a message fit to show a person."""


@dataclass(frozen=True)
class Transcript:
    text: str
    language: str | None = None


def _api_key() -> str:
    provider = settings.SPEECH_TO_TEXT_PROVIDER
    config = settings.LLM_PROVIDERS.get(provider, {})
    key = config.get("api_key", "")
    if not key:
        raise ProviderUnavailable(
            f"Speech to text needs an API key for '{provider}'. Add it to .env, or type "
            f"instead — everything else works without it."
        )
    return key


def transcribe(*, data: bytes, filename: str, content_type: str,
               language: str | None = None) -> Transcript:
    """Send audio to the configured provider and return what was said."""
    if not data:
        raise TranscriptionError("That recording was empty. Try again, a little longer.")
    if len(data) > settings.SPEECH_MAX_BYTES:
        limit_mb = settings.SPEECH_MAX_BYTES // (1024 * 1024)
        raise TranscriptionError(f"That recording is over {limit_mb} MB. Keep it shorter.")

    fields = {"model": settings.SPEECH_TO_TEXT_MODEL}
    # "unknown" lets the provider detect the language, which matters when someone speaks
    # Hindi and English in the same sentence — as most people here do.
    fields["language_code"] = language or "unknown"

    try:
        response = httpx.post(
            settings.SPEECH_TO_TEXT_URL,
            headers={"api-subscription-key": _api_key()},
            files={"file": (filename or "audio.webm", data, content_type or "audio/webm")},
            data=fields,
            timeout=settings.SPEECH_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise translate_http_error(exc, "speech-to-text") from exc
    except httpx.HTTPError as exc:
        raise TranscriptionError(
            "Could not reach the speech service. Type instead, or try again."
        ) from exc

    payload = response.json()
    text = (payload.get("transcript") or payload.get("text") or "").strip()
    if not text:
        raise TranscriptionError("I could not make out any words. Try again, a little closer.")
    logger.info("transcribed", extra={"event": "transcribe", "chars": len(text)})
    return Transcript(text=text, language=payload.get("language_code"))

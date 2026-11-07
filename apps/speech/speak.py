"""Text to speech.

Reads an answer aloud in the language it was written in. Long answers are split on
sentence boundaries so nothing is silently truncated by the provider's length cap.
"""
from __future__ import annotations

import logging
import re

import httpx
from django.conf import settings

from apps.llm.errors import ProviderUnavailable

logger = logging.getLogger("salaar.speech")

#: A sentence end, or a line break — the natural places to pause a reading.
_SENTENCE = re.compile(r"(?<=[.!?।॥])\s+|\n+")


class SpeechError(RuntimeError):
    """Speech could not be produced. Carries a message fit to show a person."""


def _api_key() -> str:
    provider = settings.SPEECH_TO_TEXT_PROVIDER
    config = settings.LLM_PROVIDERS.get(provider, {})
    key = config.get("api_key", "")
    if not key:
        raise ProviderUnavailable(
            "Reading an answer aloud needs a speech key. Add one to .env, or read the "
            "answer instead — everything else works without it."
        )
    return key


def chunk(text: str, limit: int | None = None) -> list[str]:
    """Split into pieces the provider will accept, on sentence boundaries.

    Markdown furniture is stripped first: nobody wants to hear "asterisk asterisk".
    """
    limit = limit or settings.TEXT_TO_SPEECH_MAX_CHARS
    cleaned = re.sub(r"```[\s\S]*?```", " ", text or "")     # code blocks are not read
    cleaned = re.sub(r"[*_`#>]+", " ", cleaned)                 # markdown marks
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", cleaned)  # links -> their text
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return []

    pieces: list[str] = []
    current = ""
    for sentence in _SENTENCE.split(cleaned):
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(current) + len(sentence) + 1 <= limit:
            current = f"{current} {sentence}".strip()
            continue
        if current:
            pieces.append(current)
        # A single sentence longer than the cap is split on commas, then hard-cut.
        while len(sentence) > limit:
            cut = sentence.rfind(",", 0, limit)
            cut = cut if cut > limit // 2 else limit
            pieces.append(sentence[:cut].strip())
            sentence = sentence[cut:].lstrip(", ")
        current = sentence
    if current:
        pieces.append(current)
    return pieces


def synthesize(*, text: str, language: str = "en-IN") -> list[str]:
    """Return base64 audio, one entry per chunk, in order.

    Base64 rather than bytes because that is what the provider returns and what the
    browser can turn into a playable source without a second round trip.
    """
    pieces = chunk(text)
    if not pieces:
        raise SpeechError("There is nothing to read out.")

    audio: list[str] = []
    for piece in pieces:
        try:
            response = httpx.post(
                settings.TEXT_TO_SPEECH_URL,
                headers={"api-subscription-key": _api_key()},
                json={
                    "text": piece,
                    "target_language_code": language,
                    "model": settings.TEXT_TO_SPEECH_MODEL,
                    "speaker": settings.TEXT_TO_SPEECH_SPEAKER,
                },
                timeout=settings.SPEECH_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            # Keep the provider's own words. "rejected the request (400)" is undiagnosable;
            # the body usually names the field that is wrong.
            detail = ""
            try:
                body = exc.response.json()
                detail = (body.get("error", {}).get("message")
                          or body.get("message") or body.get("detail") or "")
            except Exception:  # noqa: BLE001 - a non-JSON body is not worth failing over
                detail = (exc.response.text or "")[:200]
            logger.warning("text-to-speech rejected", extra={
                "event": "tts_rejected", "status": exc.response.status_code,
                "detail": str(detail)[:300]})
            raise SpeechError(
                f"The speech service refused the request"
                f"{f': {detail}' if detail else ''}. Check TEXT_TO_SPEECH_MODEL and "
                f"TEXT_TO_SPEECH_SPEAKER in .env."
            ) from exc
        except httpx.HTTPError as exc:
            raise SpeechError("Could not reach the speech service. Try again.") from exc

        payload = response.json()
        # Providers differ: a list of clips, or a single string.
        clips = payload.get("audios") or payload.get("audio") or payload.get("data") or []
        if isinstance(clips, str):
            clips = [clips]
        audio.extend([clip for clip in clips if clip])

    if not audio:
        raise SpeechError("The speech service returned no audio.")
    logger.info("synthesised", extra={"event": "speak", "chunks": len(audio)})
    return audio

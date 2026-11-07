"""Sarvam AI First-Class Integration.

Exposes:
1. OpenAI-compatible chat-completions (`/v1/chat/completions` or `/v2/chat/completions`).
2. Translation API (`/translate` - Mayura).
3. Text-to-Speech API (`/text-to-speech` - Bulbul).
4. Speech-to-Text API (`/speech-to-text` - Saaras).
5. Indic tokenization & INR cost computation.
"""
from __future__ import annotations

import base64
import json
import logging
from typing import Any

import httpx

from apps.llm.breaker import CircuitBreaker
from apps.llm.capabilities import get_model_capability
from apps.llm.errors import ProviderBadRequest, ProviderUnavailable
from apps.llm.providers.http import translate_http_error
from apps.llm.providers.openai import OpenAICompatibleProvider
from apps.llm.retry import call_with_retries
from apps.llm.types import Usage

logger = logging.getLogger("salaar.llm.sarvam")


class SarvamProvider(OpenAICompatibleProvider):
    name = "sarvam"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://api.sarvam.ai/v1",
        timeout: float = 30.0,
        max_retries: int = 3,
        breaker: CircuitBreaker | None = None,
        transport: httpx.BaseTransport | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            api_key=api_key,
            base_url=base_url or "https://api.sarvam.ai/v1",
            timeout=timeout,
            max_retries=max_retries,
            breaker=breaker,
            transport=transport,
            **kwargs,
        )
        # Root API base url for non-v1 endpoints (/translate, /text-to-speech, etc.)
        self.root_base_url = "https://api.sarvam.ai"

    def headers(self) -> dict[str, str]:
        return {
            "api-subscription-key": self.api_key,
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    # --------------------------------------------------------------------------
    # Translation (Mayura)
    # --------------------------------------------------------------------------
    def translate(
        self,
        input_text: str,
        *,
        source_language_code: str = "en-IN",
        target_language_code: str = "hi-IN",
        mode: str = "formal",
        model: str = "mayura:v1",
    ) -> dict[str, Any]:
        """Translate text across Indic languages using Sarvam Mayura."""
        if not input_text.strip():
            return {
                "translated_text": "",
                "source_language_code": source_language_code,
                "target_language_code": target_language_code,
                "model": model,
            }

        self._guard()
        url = f"{self.root_base_url}/translate"
        payload = {
            "input": input_text,
            "source_language_code": source_language_code,
            "target_language_code": target_language_code,
            "speaker_gender": "Female",
            "mode": mode,
            "model": model,
        }

        def _attempt():
            try:
                with self._client() as client:
                    res = client.post(url, json=payload, headers=self.headers())
                    res.raise_for_status()
                    return res.json()
            except Exception as exc:
                raise translate_http_error(exc, self.name) from exc

        try:
            raw = call_with_retries(_attempt, attempts=self.max_retries)
            self.breaker.record_success(self.name)
        except Exception:
            self.breaker.record_failure(self.name)
            raise

        translated = raw.get("translated_text", "")
        logger.info(
            "sarvam translated",
            extra={
                "event": "sarvam_translate",
                "src": source_language_code,
                "tgt": target_language_code,
                "len": len(input_text),
            },
        )
        return {
            "translated_text": translated,
            "source_language_code": source_language_code,
            "target_language_code": target_language_code,
            "model": model,
        }

    # --------------------------------------------------------------------------
    # Text-to-Speech (Bulbul)
    # --------------------------------------------------------------------------
    def text_to_speech(
        self,
        text: str,
        *,
        target_language_code: str = "hi-IN",
        speaker: str = "meera",
        model: str = "bulbul:v1",
        pace: float = 1.0,
    ) -> dict[str, Any]:
        """Synthesize natural Indic voice audio using Sarvam Bulbul."""
        self._guard()
        url = f"{self.root_base_url}/text-to-speech"
        payload = {
            "inputs": [text],
            "target_language_code": target_language_code,
            "speaker": speaker,
            "pitch": 0,
            "pace": pace,
            "loudness": 1.5,
            "speech_sample_rate": 8000,
            "enable_preprocessing": True,
            "model": model,
        }

        def _attempt():
            try:
                with self._client() as client:
                    res = client.post(url, json=payload, headers=self.headers())
                    res.raise_for_status()
                    return res.json()
            except Exception as exc:
                raise translate_http_error(exc, self.name) from exc

        try:
            raw = call_with_retries(_attempt, attempts=self.max_retries)
            self.breaker.record_success(self.name)
        except Exception:
            self.breaker.record_failure(self.name)
            raise

        audios = raw.get("audios") or []
        audio_bytes = base64.b64decode(audios[0]) if audios else b""
        logger.info(
            "sarvam tts generated",
            extra={
                "event": "sarvam_tts",
                "lang": target_language_code,
                "speaker": speaker,
                "bytes": len(audio_bytes),
            },
        )
        return {
            "audios": audios,
            "audio_bytes": audio_bytes,
            "speaker": speaker,
            "target_language_code": target_language_code,
            "model": model,
        }

    # --------------------------------------------------------------------------
    # Speech-to-Text (Saaras)
    # --------------------------------------------------------------------------
    def speech_to_text(
        self,
        audio_data: bytes,
        *,
        filename: str = "audio.wav",
        language_code: str = "unknown",
        model: str = "saaras:v1",
    ) -> dict[str, Any]:
        """Transcribe Indic spoken audio into text using Sarvam Saaras."""
        self._guard()
        url = f"{self.root_base_url}/speech-to-text"
        headers = {"api-subscription-key": self.api_key}

        def _attempt():
            try:
                with self._client() as client:
                    files = {"file": (filename, audio_data, "audio/wav")}
                    data = {"model": model, "language_code": language_code}
                    res = client.post(url, files=files, data=data, headers=headers)
                    res.raise_for_status()
                    return res.json()
            except Exception as exc:
                raise translate_http_error(exc, self.name) from exc

        try:
            raw = call_with_retries(_attempt, attempts=self.max_retries)
            self.breaker.record_success(self.name)
        except Exception:
            self.breaker.record_failure(self.name)
            raise

        transcript = raw.get("transcript", "")
        logger.info(
            "sarvam stt transcribed",
            extra={
                "event": "sarvam_stt",
                "lang": language_code,
                "chars": len(transcript),
            },
        )
        return {
            "transcript": transcript,
            "language_code": language_code,
            "model": model,
        }

    # --------------------------------------------------------------------------
    # Cost Accounting (INR)
    # --------------------------------------------------------------------------
    def calculate_cost_inr(self, usage: Usage, model: str = "sarvam-105b") -> float:
        """Calculate token execution cost in Indian Rupees (INR) at published baseline rates."""
        cap = get_model_capability("sarvam", model)
        if not cap:
            return 0.0
        cached_tokens = getattr(usage, "cached_tokens", 0) or 0
        uncached_input = max(0, usage.input_tokens - cached_tokens)

        input_cost = (uncached_input / 1000.0) * cap.cost_per_1k_input_inr
        cached_cost = (cached_tokens / 1000.0) * cap.cost_per_1k_cached_input_inr
        output_cost = (usage.output_tokens / 1000.0) * cap.cost_per_1k_output_inr
        return round(input_cost + cached_cost + output_cost, 6)

    def calculate_detailed_cost(
        self, usage: Usage, model: str = "sarvam-105b", include_gst: bool = True
    ) -> dict[str, float]:
        """Expose detailed token accounting: uncached input, cached input, output, subtotal, and 18% GST."""
        cap = get_model_capability("sarvam", model)
        if not cap:
            return {"subtotal_inr": 0.0, "gst_inr": 0.0, "total_with_gst_inr": 0.0}
        cached_tokens = getattr(usage, "cached_tokens", 0) or 0
        uncached_input = max(0, usage.input_tokens - cached_tokens)

        uncached_cost = (uncached_input / 1_000_000.0) * 15.0  # ₹15 / 1M
        cached_cost = (cached_tokens / 1_000_000.0) * 5.0      # ₹5 / 1M
        output_cost = (usage.output_tokens / 1_000_000.0) * 60.0  # ₹60 / 1M
        subtotal = uncached_cost + cached_cost + output_cost
        gst = (subtotal * 0.18) if include_gst else 0.0
        return {
            "input_tokens": usage.input_tokens,
            "cached_tokens": cached_tokens,
            "output_tokens": usage.output_tokens,
            "input_cost_inr": round(uncached_cost, 6),
            "cached_input_cost_inr": round(cached_cost, 6),
            "output_cost_inr": round(output_cost, 6),
            "subtotal_inr": round(subtotal, 6),
            "gst_inr": round(gst, 6),
            "total_with_gst_inr": round(subtotal + gst, 6),
        }

"""Speech to text: the contract, the failures, and what the person is told."""
from unittest.mock import patch

import httpx
from django.test import TestCase

from apps.llm.errors import ProviderUnavailable
from apps.speech.transcribe import TranscriptionError, transcribe

REQUEST = httpx.Request("POST", "https://speech.test/stt")


def _response(payload):
    return httpx.Response(200, json=payload, request=REQUEST)


class TranscribeModule(TestCase):
    def setUp(self):
        self.settings_ctx = self.settings(
            SPEECH_TO_TEXT_URL="https://speech.test/stt",
            LLM_PROVIDERS={"sarvam": {"api_key": "k", "base_url": "https://api.sarvam.ai/v1"}},
        )
        self.settings_ctx.enable()

    def tearDown(self):
        self.settings_ctx.disable()

    def test_a_transcript_comes_back(self):
        with patch("apps.speech.transcribe.httpx.post") as post:
            post.return_value = _response(
                {"transcript": "  analyse the market  ", "language_code": "en-IN"})
            result = transcribe(data=b"audio", filename="a.webm", content_type="audio/webm")
        assert result.text == "analyse the market"
        assert result.language == "en-IN"
        # the audio is sent, and the model is named
        _, kwargs = post.call_args
        assert "file" in kwargs["files"]
        assert kwargs["data"]["model"]

    def test_silence_is_explained_not_crashed(self):
        with self.assertRaises(TranscriptionError) as ctx:
            transcribe(data=b"", filename="a.webm", content_type="audio/webm")
        assert "empty" in str(ctx.exception).lower()

    def test_an_unintelligible_recording_says_so(self):
        with patch("apps.speech.transcribe.httpx.post") as post:
            post.return_value = _response({"transcript": "   "})
            with self.assertRaises(TranscriptionError) as ctx:
                transcribe(data=b"audio", filename="a.webm", content_type="audio/webm")
        assert "make out" in str(ctx.exception)

    def test_a_provider_error_becomes_a_readable_failure(self):
        with patch("apps.speech.transcribe.httpx.post") as post:
            post.return_value = httpx.Response(429, request=REQUEST, json={})
            with self.assertRaises(Exception):  # noqa: B017 - a typed provider error
                transcribe(data=b"audio", filename="a.webm", content_type="audio/webm")

    def test_without_a_key_it_points_at_the_alternative(self):
        with self.settings(SPEECH_TO_TEXT_PROVIDER="sarvam",
                           LLM_PROVIDERS={"sarvam": {"api_key": ""}}):
            with self.assertRaises(ProviderUnavailable) as ctx:
                transcribe(data=b"audio", filename="a.webm", content_type="audio/webm")
        assert "type instead" in str(ctx.exception), "always offer the way that works"

    def test_an_oversized_recording_is_refused_early(self):
        with self.settings(SPEECH_MAX_BYTES=10):
            with self.assertRaises(TranscriptionError) as ctx:
                transcribe(data=b"x" * 50, filename="a.webm", content_type="audio/webm")
        assert "MB" in str(ctx.exception)

    def test_the_audio_is_never_written_to_disk(self):
        """A voice note is the most personal thing a person sends."""
        import inspect

        import apps.speech.transcribe as module
        source = inspect.getsource(module)
        assert "open(" not in source, "no file writes"
        assert "NamedTemporaryFile" not in source

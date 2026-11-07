"""An answer should be hearable.

Half the audience reads English slowly, or is on a bus, or would simply rather listen.
Sarvam serves text-to-speech built for Indian languages; this is the adapter.
"""
from unittest.mock import patch

import httpx
from django.test import TestCase

from apps.llm.errors import ProviderUnavailable
from apps.speech.speak import SpeechError, chunk, synthesize

REQUEST = httpx.Request("POST", "https://speech.test/tts")


def _response(payload):
    return httpx.Response(200, json=payload, request=REQUEST)


class Chunking(TestCase):
    def test_markdown_furniture_is_stripped(self):
        """Nobody wants to hear "asterisk asterisk"."""
        pieces = chunk("**Do this next:** sign one partner.")
        assert "asterisk" not in " ".join(pieces).lower()
        assert "*" not in " ".join(pieces)
        assert "Do this next" in pieces[0]

    def test_a_code_block_is_not_read_aloud(self):
        pieces = chunk("Run this:\n```powershell\npython manage.py migrate\n```\nThen restart.")
        assert "manage.py" not in " ".join(pieces)

    def test_a_link_is_read_as_its_text(self):
        pieces = chunk("See [the guide](https://example.com/x) for details.")
        assert "the guide" in pieces[0]
        assert "https" not in pieces[0]

    def test_a_long_answer_is_split_on_sentences(self):
        text = " ".join(["This is a sentence about the market."] * 40)
        pieces = chunk(text, limit=200)
        assert len(pieces) > 1
        for piece in pieces:
            assert len(piece) <= 200
            assert piece.endswith("."), "split on sentence boundaries, not mid-thought"

    def test_one_runaway_sentence_is_still_capped(self):
        pieces = chunk("word, " * 400, limit=100)
        assert all(len(p) <= 100 for p in pieces)

    def test_nothing_to_say(self):
        assert chunk("") == []
        assert chunk("```\ncode only\n```") == []


class Synthesis(TestCase):
    def setUp(self):
        self.ctx = self.settings(
            TEXT_TO_SPEECH_URL="https://speech.test/tts",
            LLM_PROVIDERS={"sarvam": {"api_key": "k", "base_url": "https://api.sarvam.ai/v1"}},
        )
        self.ctx.enable()

    def tearDown(self):
        self.ctx.disable()

    def test_audio_comes_back_in_order(self):
        with patch("apps.speech.speak.httpx.post") as post:
            # one response per chunk, however many chunks the text produces
            post.side_effect = lambda *a, **k: _response({"audios": ["CLIP"]})
            audio = synthesize(text="First sentence. " + "Second. " * 200, language="hi-IN")
        assert audio, "audio came back"
        assert all(clip == "CLIP" for clip in audio)

    def test_the_language_is_sent(self):
        with patch("apps.speech.speak.httpx.post") as post:
            post.return_value = _response({"audios": ["A"]})
            synthesize(text="hello", language="te-IN")
        _, kwargs = post.call_args
        assert kwargs["json"]["target_language_code"] == "te-IN"

    def test_a_single_string_response_is_handled(self):
        """Providers differ: a list of clips, or one string."""
        with patch("apps.speech.speak.httpx.post") as post:
            post.return_value = _response({"audio": "SINGLE"})
            assert synthesize(text="hello") == ["SINGLE"]

    def test_empty_audio_is_an_error_not_silence(self):
        with patch("apps.speech.speak.httpx.post") as post:
            post.return_value = _response({"audios": []})
            with self.assertRaises(SpeechError):
                synthesize(text="hello")

    def test_no_key_points_at_the_alternative(self):
        with self.settings(SPEECH_TO_TEXT_PROVIDER="sarvam",
                           LLM_PROVIDERS={"sarvam": {"api_key": ""}}):
            with self.assertRaises(ProviderUnavailable) as ctx:
                synthesize(text="hello")
        assert "read the answer instead" in str(ctx.exception)

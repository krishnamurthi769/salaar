"""The live verifier, tested against a server that answers like Sarvam.

The verifier is only useful if it reports the truth. So these tests give it a real HTTP
server with real responses — and, just as importantly, real failures — and check that it
says PASS and FAIL in the right places.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from apps.ops import verify
from apps.ops.verify import Result, run

pytestmark = pytest.mark.django_db


class _Handler(BaseHTTPRequestHandler):
    """Mimics the four Sarvam endpoints the verifier calls."""

    def log_message(self, *args):  # keep the test output clean
        pass

    def _json(self, status: int, body: dict) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)

        if "/translate" in self.path:
            return self._json(200, {"translated_text": "టీ షాప్ నడపాలా?"})
        if "/text-to-speech" in self.path:
            return self._json(200, {"audios": ["UklGRg=="], "speaker": "anushka"})
        if "/speech-to-text" in self.path:
            return self._json(200, {"transcript": "", "language_code": "en-IN"})
        return self._json(404, {"error": "unknown"})


@pytest.fixture(scope="module")
def server():
    httpd = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield base
    httpd.shutdown()


@pytest.fixture
def pointed(server, settings):
    settings.SARVAM_API_KEY = "test-key"
    settings.TRANSLATE_URL = f"{server}/translate"
    settings.TEXT_TO_SPEECH_URL = f"{server}/text-to-speech"
    settings.SPEECH_TO_TEXT_URL = f"{server}/speech-to-text"
    return server


class TestWithoutAKey:
    def test_everything_is_skipped_not_failed(self, settings):
        """No key is not a failure — it is 'not yet'."""
        settings.SARVAM_API_KEY = ""
        report = run()
        assert report.skipped_count == len(verify.CHECKS)
        assert report.failed == 0
        assert report.healthy is True

    def test_the_reason_names_the_variable(self, settings):
        settings.SARVAM_API_KEY = ""
        result = run(["chat"]).results[0]
        assert "SARVAM_API_KEY" in result.detail


class TestFindingTheKey:
    """The key lives inside LLM_PROVIDERS, not as a top-level setting.

    An earlier version of the verifier looked only at `settings.SARVAM_API_KEY`, so it
    reported "no key" while a perfectly good key sat in `.env`. These tests pin the fix.
    """

    def test_it_finds_the_key_inside_the_provider_config(self, settings):
        providers = {k: dict(v) for k, v in settings.LLM_PROVIDERS.items()}
        providers["sarvam"] = {**providers.get("sarvam", {}), "api_key": "sk_from_provider"}
        settings.LLM_PROVIDERS = providers
        assert verify._key() == "sk_from_provider"

    def test_it_still_accepts_a_top_level_setting(self, settings):
        settings.SARVAM_API_KEY = "sk_top_level"
        assert verify._key() == "sk_top_level"

    def test_no_key_anywhere_is_empty_not_an_error(self, settings):
        settings.SARVAM_API_KEY = ""
        providers = {k: {**v, "api_key": ""} for k, v in settings.LLM_PROVIDERS.items()}
        settings.LLM_PROVIDERS = providers
        assert verify._key() == ""

    def test_the_failure_explains_what_was_checked(self, settings):
        settings.SARVAM_API_KEY = ""
        lines = verify.where_it_looked()
        assert any("LLM_PROVIDERS" in line for line in lines)
        assert any(".env" in line for line in lines)


class TestItChecksSarvamSpecifically:
    """`verify_sarvam` must check Sarvam, whatever the app defaults to.

    A live run failed with "openai is unreachable" because the verifier used the app's
    default provider. That told the user nothing about Sarvam — the one thing they asked.
    """

    def test_it_picks_sarvam_even_when_the_default_is_another(self, settings):
        settings.LLM_DEFAULT_PROVIDER = "openai"
        settings.LLM_FAST_PROVIDER = "openai"
        config = verify._provider_config()
        assert "sarvam" in config.get("base_url", "").lower()

    def test_it_still_falls_back_when_there_is_no_sarvam_entry(self, settings):
        settings.LLM_PROVIDERS = {"fake": {"kind": "fake"}}
        settings.LLM_DEFAULT_PROVIDER = "fake"
        assert verify._provider_config() == {"kind": "fake"}


class TestTheProviderContract:
    """The verifier must call the provider the way the provider actually works.

    It used to pass raw dicts where `complete()` expects `ChatMessage` objects, so both
    chat checks failed instantly with `'dict' object has no attribute 'to_dict'` — against
    a real key, at 0ms, with no request made. The live run caught it; this keeps it caught.
    """

    def test_chat_passes_typed_messages(self, settings, monkeypatch):
        from apps.llm.types import ChatMessage

        seen = {}

        class Spy:
            name = "spy"

            def __init__(self, **kwargs):
                pass

            def complete(self, messages, **kwargs):
                seen["messages"] = messages

                class C:
                    text = "ok"
                    model = "m"
                    reasoning = ""

                    class usage:
                        total = 1
                return C()

        monkeypatch.setattr("apps.llm.providers.openai.OpenAICompatibleProvider", Spy)
        monkeypatch.setattr(verify, "_key", lambda: "sk_test")
        result = verify.check_chat()
        assert result.ok, result.detail
        assert all(isinstance(m, ChatMessage) for m in seen["messages"])

    def test_the_model_comes_from_the_config(self, settings):
        assert verify._model({"models": {"fast": "sarvam-105b"}}) == "sarvam-105b"
        assert verify._model({"model": "single"}) == "single"
        assert verify._model({}) == ""


class TestTheDiagnosis:
    """The error has to name the actual mistake, because guessing wrong costs the most time."""

    def test_it_spots_an_edited_template(self, settings, tmp_path, monkeypatch):
        (tmp_path / ".env.example").write_text("SARVAM_API_KEY=sk_typed_into_template\n")
        monkeypatch.setattr(settings, "BASE_DIR", tmp_path)
        assert ".env.example" in verify.diagnose()

    def test_it_spots_an_empty_value(self, settings, tmp_path, monkeypatch):
        (tmp_path / ".env").write_text("SARVAM_API_KEY=\n")
        monkeypatch.setattr(settings, "BASE_DIR", tmp_path)
        assert "empty" in verify.diagnose()

    def test_it_spots_a_missing_line(self, settings, tmp_path, monkeypatch):
        (tmp_path / ".env").write_text("DJANGO_DEBUG=true\n")
        monkeypatch.setattr(settings, "BASE_DIR", tmp_path)
        assert "no SARVAM_API_KEY line" in verify.diagnose()

    def test_a_commented_line_is_not_a_key(self, settings, tmp_path, monkeypatch):
        (tmp_path / ".env").write_text("# SARVAM_API_KEY=sk_commented_out\n")
        monkeypatch.setattr(settings, "BASE_DIR", tmp_path)
        assert "no SARVAM_API_KEY line" in verify.diagnose()


class TestWithAKey:
    def test_translate_parses_the_response(self, pointed):
        result = verify.check_translate()
        assert result.ok, result.detail
        assert "టీ" in result.sample

    def test_tts_reads_the_audio_out(self, pointed):
        result = verify.check_tts()
        assert result.ok, result.detail
        assert "bytes of audio" in result.detail

    def test_stt_accepts_silence(self, pointed):
        result = verify.check_stt()
        assert result.ok, result.detail

    def test_a_404_is_reported_with_the_providers_words(self, pointed, settings):
        """A verifier that softens bad news is worse than none."""
        settings.TRANSLATE_URL = f"{pointed}/nope"
        result = verify.check_translate()
        assert not result.ok
        assert "404" in result.detail

    def test_the_report_is_unhealthy_when_one_check_fails(self, pointed, settings, monkeypatch):
        settings.TRANSLATE_URL = f"{pointed}/nope"
        monkeypatch.setattr(verify, "check_chat", lambda: Result("chat", True, sample="ok"))
        monkeypatch.setattr(verify, "check_stream", lambda: Result("stream", True))
        report = run(["chat", "stream", "translate"])
        assert report.failed == 1
        assert report.healthy is False

    def test_every_result_carries_a_latency(self, pointed):
        result = run(["translate"]).results[0]
        assert result.latency_ms >= 0


class TestTheErrorKeepsTheProvidersWords:
    """A 400 that hides its reason is unactionable.

    The live run said only "rejected the request (400)". Sarvam had actually said which
    field was wrong; we were discarding it. Four bugs were found the slow way because of
    this, so it is pinned here.
    """

    def _error(self, status, body):
        import httpx

        from apps.llm.providers.http import translate_http_error

        request = httpx.Request("POST", "https://api.sarvam.ai/v1/chat/completions")
        response = httpx.Response(status, request=request, json=body)
        exc = httpx.HTTPStatusError(str(status), request=request, response=response)
        return translate_http_error(exc, "sarvam")

    def test_a_400_carries_the_body(self):
        message = str(self._error(400, {"error": {"message": "body.max_tokens invalid"}}))
        assert "max_tokens" in message

    def test_an_auth_failure_carries_the_body(self):
        message = str(self._error(401, {"error": {"message": "invalid api key"}}))
        assert "invalid api key" in message

    def test_a_long_body_is_trimmed_not_dropped(self):
        message = str(self._error(400, {"error": {"message": "x" * 900}}))
        assert "…" in message
        assert len(message) < 500


class TestStreamingFallback:
    """An endpoint that rejects `stream: false` should still answer.

    Sarvam's V1 returns 400 for a non-streaming call while streaming works, so a caller
    asking for one completion used to fail outright.
    """

    def test_a_rejected_non_stream_call_collects_the_stream(self, settings, monkeypatch):
        from apps.llm.errors import ProviderBadRequest
        from apps.llm.providers.openai import OpenAICompatibleProvider
        from apps.llm.types import ChatMessage

        provider = OpenAICompatibleProvider(
            api_key="sk_test", base_url="https://api.sarvam.ai/v1", timeout=5.0)

        def refuse(*args, **kwargs):
            raise ProviderBadRequest("sarvam rejected the request (400).")

        monkeypatch.setattr(provider, "post_json", refuse)
        monkeypatch.setattr(provider, "stream", lambda *a, **k: iter(["Hello", " there"]))

        result = provider.complete([ChatMessage(role="user", content="hi")], model="m")
        assert result.text == "Hello there"

    def test_it_does_not_swallow_other_failures(self, settings, monkeypatch):
        from apps.llm.errors import ProviderAuthError
        from apps.llm.providers.openai import OpenAICompatibleProvider
        from apps.llm.types import ChatMessage

        provider = OpenAICompatibleProvider(
            api_key="sk_test", base_url="https://api.sarvam.ai/v1", timeout=5.0)

        def refuse(*args, **kwargs):
            raise ProviderAuthError("bad key")

        monkeypatch.setattr(provider, "post_json", refuse)
        with pytest.raises(ProviderAuthError):
            provider.complete([ChatMessage(role="user", content="hi")], model="m")


class TestTheProbe:
    """When a 400 has no body, find the offending field by sending one at a time."""

    def test_it_tries_progressively_richer_payloads(self, settings, monkeypatch):
        settings.LLM_PROVIDERS = {
            "sarvam": {"kind": "sarvam", "api_key": "sk_t",
                       "base_url": "https://api.sarvam.ai/v1",
                       "models": {"fast": "m"}},
        }
        seen = []

        def post(path, payload):
            seen.append(dict(payload))
            # reject anything carrying `stream`
            if "stream" in payload:
                from apps.llm.errors import ProviderBadRequest
                raise ProviderBadRequest("400")
            return {"ok": True}

        from apps.llm.providers.openai import OpenAICompatibleProvider

        monkeypatch.setattr(OpenAICompatibleProvider, "post_json",
                            lambda self, p, payload: post(p, payload))
        results = verify.probe_chat()
        assert len(results) == len(verify._PROBES)
        assert any(error == "" for _label, _s, error in results), "nothing was accepted"
        # the first probe is the smallest, and it must not carry optional fields
        assert set(seen[0]) == {"model", "messages"}


class TestTheProviderNamesItself:
    """A Sarvam failure must not say "openai"."""

    def test_the_name_comes_from_the_host(self):
        from apps.llm.providers.openai import OpenAICompatibleProvider

        provider = OpenAICompatibleProvider(
            api_key="k", base_url="https://api.sarvam.ai/v1", timeout=5.0)
        assert provider.name == "sarvam"

    def test_an_unknown_host_is_called_a_provider(self):
        from apps.llm.providers.openai import OpenAICompatibleProvider

        provider = OpenAICompatibleProvider(
            api_key="k", base_url="https://example.test/v1", timeout=5.0)
        assert provider.name == "provider"

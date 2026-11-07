"""Tests for Phase 06: Sarvam AI First-Class Indic Integration.

Covers:
- Capability registry queries for Indic models
- Chat completion, translation (Mayura), TTS (Bulbul), STT (Saaras)
- INR token pricing calculations
- Indic language routing in ModelRouter
- Error translation and retry resilience
- Multilingual evaluation harness
"""
from __future__ import annotations

import base64
import json
from unittest.mock import MagicMock

import httpx
import pytest

from apps.llm.breaker import CircuitBreaker
from apps.llm.capabilities import (
    CapabilityService,
    Modality,
    find_best_model_for,
    get_model_capability,
)
from apps.llm.errors import ProviderBadRequest, ProviderUnavailable
from apps.llm.providers.sarvam import SarvamProvider
from apps.llm.router import ModelRouter
from apps.llm.sarvam_eval import (
    STARTUP_INDIC_BENCHMARK,
    EvalItem,
    SarvamMultilingualEvaluator,
)
from apps.llm.types import ChatMessage, Completion, Usage


def test_sarvam_capability_registry():
    cap_105b = get_model_capability("sarvam", "sarvam-105b")
    assert cap_105b is not None
    assert cap_105b.context_window == 131072
    assert "hi-IN" in cap_105b.supported_languages
    assert "te-IN" in cap_105b.supported_languages
    assert cap_105b.cost_per_1k_input_inr == 0.015
    assert cap_105b.cost_per_1k_cached_input_inr == 0.005
    assert cap_105b.cost_per_1k_output_inr == 0.060

    cap_trans = find_best_model_for(CapabilityService.TRANSLATION, language="hi-IN")
    assert cap_trans is not None
    assert cap_trans.model == "mayura:v1"

    cap_tts = find_best_model_for(CapabilityService.TEXT_TO_SPEECH, language="te-IN")
    assert cap_tts is not None
    assert cap_tts.model == "bulbul:v1"

    cap_stt = find_best_model_for(CapabilityService.SPEECH_TO_TEXT, language="kn-IN")
    assert cap_stt is not None
    assert cap_stt.model == "saaras:v1"


def test_sarvam_inr_cost_calculation():
    provider = SarvamProvider(api_key="test-key")
    usage = Usage(input_tokens=2000, output_tokens=1000)
    # Published baseline rates: ₹15/1M input (0.015/1k), ₹60/1M output (0.060/1k)
    # 2k input * 0.015 = 0.030, 1k output * 0.060 = 0.060 -> total 0.090 INR
    cost = provider.calculate_cost_inr(usage, model="sarvam-105b")
    assert cost == 0.09

    detailed = provider.calculate_detailed_cost(usage, model="sarvam-105b", include_gst=True)
    assert detailed["subtotal_inr"] == 0.09
    assert detailed["gst_inr"] == round(0.09 * 0.18, 6)
    assert detailed["total_with_gst_inr"] == round(0.09 * 1.18, 6)


def test_sarvam_chat_completion_mock():
    seen_headers = {}

    def handler(request):
        seen_headers.update(dict(request.headers))
        return httpx.Response(200, json={
            "id": "chatcmpl-123",
            "object": "chat.completion",
            "created": 1700000000,
            "model": "sarvam-105b",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "नमस्ते! मैं सालार हूँ।"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
        })

    provider = SarvamProvider(api_key="sarvam-secret-token", transport=httpx.MockTransport(handler))
    messages = [ChatMessage(role="user", content="नमस्ते")]
    res = provider.complete(messages, model="sarvam-105b")

    assert res.text == "नमस्ते! मैं सालार हूँ।"
    assert res.usage.input_tokens == 12
    assert res.usage.output_tokens == 8
    assert seen_headers.get("api-subscription-key") == "sarvam-secret-token"
    assert "Bearer sarvam-secret-token" in seen_headers.get("authorization", "")


def test_sarvam_translation_mayura():
    def handler(request):
        assert str(request.url) == "https://api.sarvam.ai/translate"
        payload = json.loads(request.content)
        assert payload["source_language_code"] == "en-IN"
        assert payload["target_language_code"] == "te-IN"
        return httpx.Response(200, json={
            "translated_text": "హైదరాబాద్‌లో మీ క్లౌడ్ కిచెన్ ప్రారంభించండి."
        })

    provider = SarvamProvider(api_key="sarvam-secret-token", transport=httpx.MockTransport(handler))
    result = provider.translate(
        "Launch your cloud kitchen in Hyderabad.",
        source_language_code="en-IN",
        target_language_code="te-IN",
    )

    assert result["translated_text"] == "హైదరాబాద్‌లో మీ క్లౌడ్ కిచెన్ ప్రారంభించండి."
    assert result["source_language_code"] == "en-IN"
    assert result["target_language_code"] == "te-IN"

    # Empty string optimization
    assert provider.translate("   ")["translated_text"] == ""


def test_sarvam_text_to_speech_bulbul():
    dummy_wav_b64 = base64.b64encode(b"RIFFdummydataWAVE").decode("utf-8")

    def handler(request):
        assert str(request.url) == "https://api.sarvam.ai/text-to-speech"
        return httpx.Response(200, json={"audios": [dummy_wav_b64]})

    provider = SarvamProvider(api_key="sarvam-secret-token", transport=httpx.MockTransport(handler))
    res = provider.text_to_speech("வணக்கம்", target_language_code="ta-IN")
    assert res["target_language_code"] == "ta-IN"
    assert res["audio_bytes"] == b"RIFFdummydataWAVE"


def test_sarvam_speech_to_text_saaras():
    def handler(request):
        assert str(request.url) == "https://api.sarvam.ai/speech-to-text"
        return httpx.Response(200, json={"transcript": "नमस्ते, मुझे नया बिजनेस शुरू करना है।"})

    provider = SarvamProvider(api_key="sarvam-secret-token", transport=httpx.MockTransport(handler))
    res = provider.speech_to_text(b"dummy_audio_bytes", language_code="hi-IN")
    assert res["transcript"] == "नमस्ते, मुझे नया बिजनेस शुरू करना है।"
    assert res["language_code"] == "hi-IN"


def test_indic_model_routing():
    sarvam_provider = SarvamProvider(api_key="mock-key")
    router = ModelRouter(providers={"sarvam": sarvam_provider})

    # When language is Hindi, routes to Sarvam
    choice_hi = router.choose(tier="strong", language="hi-IN")
    assert choice_hi.provider == "sarvam"
    assert choice_hi.model == "sarvam-105b"

    # Fast tier routes to sarvam-2b
    choice_te_fast = router.choose(tier="fast", language="te-IN")
    assert choice_te_fast.provider == "sarvam"
    assert choice_te_fast.model == "sarvam-2b"


def test_sarvam_error_resilience():
    def handler(request):
        return httpx.Response(500, text="Internal Server Error")

    breaker = CircuitBreaker(threshold=2, reset_after=60.0)
    provider = SarvamProvider(
        api_key="sarvam-key",
        max_retries=1,
        breaker=breaker,
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(ProviderUnavailable):
        provider.complete([ChatMessage(role="user", content="Hi")], model="sarvam-105b")


def test_sarvam_multilingual_evaluator():
    mock_provider = MagicMock()

    def mock_complete(messages, model="sarvam-105b", **kwargs):
        prompt = messages[-1].content
        # Return canned text matching benchmark keywords
        if "ग्रॉस मार्जिन" in prompt:
            text = "क्लाउड किचन में AOV ₹320 पर 32% फ़ूड कॉस्ट और 22% कमीशन के बाद ग्रॉस मार्जिन 46% होगा।"
        elif "హైదరాబాద్" in prompt:
            text = "హైదరాబాద్‌లో వ్యాపారానికి FSSAI మరియు GHMC ట్రేడ్ లైసెన్స్ తప్పనిసరి."
        elif "பிரேக்-ஈவன்" in prompt:
            text = "மாதாந்திர பிரேக்-ஈவன் அடைய 421 ஆர்டர்கள் தேவை."
        elif "CapEx" in prompt:
            text = "₹5,00,000 ಒಟ್ಟು ಬಜೆಟ್‌ನಲ್ಲಿ 44% CapEx ಮತ್ತು 56% OpEx ಇರಬೇಕು."
        elif "composition" in prompt:
            text = "Online food delivery restaurants regular GST under section 9(5) mein aate hain, composition scheme input tax credit nahi deti."
        else:
            text = "Execution milestones: 30 days CapEx fit-out, 60 days FSSAI & licensing, 90 days break-even scale on OpEx."

        return Completion(
            text=text,
            provider="sarvam",
            model=model,
            usage=Usage(input_tokens=100, output_tokens=50),
        )

    mock_provider.complete.side_effect = mock_complete
    evaluator = SarvamMultilingualEvaluator(provider=mock_provider)

    report = evaluator.run_benchmark()
    assert report.total_evals == len(STARTUP_INDIC_BENCHMARK)
    assert report.pass_rate == 100.0
    assert report.passed_evals == len(STARTUP_INDIC_BENCHMARK)
    assert report.total_cost_inr > 0.0

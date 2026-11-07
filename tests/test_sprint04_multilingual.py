"""Sprint 4 Remediation Regression Tests:
- Natural Hinglish and code-mixed detection and directives.
- Language propagation to router and Sarvam models.
- Multilingual consistency across Telugu, Hindi, and English.
"""
from __future__ import annotations

import pytest

from apps.llm.providers.sarvam import SarvamProvider
from apps.llm.router import ModelRouter
from apps.pipeline.language import HINGLISH, detect, directive, resolve


def test_hinglish_code_mixed_detection():
    # Canonical founder Hinglish query
    prompt = "Swiggy Zomato cloud kitchen ke liye GST composition scheme better hai ya regular?"
    lang = detect(prompt)
    assert lang.code == "hi-Latn"
    assert lang.name == "Hinglish"

    # Verify directive specifies Roman Hindi and English business terms
    rule = directive(lang)
    assert "Hinglish" in rule
    assert "Roman-script Hindi" in rule
    assert "GST composition scheme" in rule
    assert "Do NOT use Devanagari script" in rule


def test_telugu_and_hindi_detection():
    # Pure Telugu
    te_prompt = "హైదరాబాద్‌లో క్లౌడ్ కిచెన్ ప్రారంభించడానికి లైసెన్స్ ఏమిటి?"
    assert detect(te_prompt).code == "te-IN"

    # Pure Devanagari Hindi
    hi_prompt = "क्लाउड किचन के लिए कितना बजट चाहिए?"
    assert detect(hi_prompt).code == "hi-IN"

    # Standard English
    en_prompt = "What are the legal requirements for a cloud kitchen?"
    assert detect(en_prompt).code == "en-IN"


def test_router_handles_hinglish_routing():
    provider = SarvamProvider(api_key="mock-key")
    router = ModelRouter(providers={"sarvam": provider})

    choice = router.choose(tier="strong", language="hi-Latn")
    assert choice.provider == "sarvam"
    assert choice.model == "sarvam-105b"


def test_resolve_respects_explicit_override():
    # User types English but explicitly chose Hinglish
    lang = resolve("hi-Latn", "What is the best tax structure?")
    assert lang.code == "hi-Latn"

    # Auto resolves to detected
    lang_auto = resolve("auto", "kitna paisa lagega cloud kitchen ke liye?")
    assert lang_auto.code == "hi-Latn"

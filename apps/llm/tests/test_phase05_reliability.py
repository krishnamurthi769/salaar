"""Tests for Phase 05: SALAAR Reliability, AI Evaluation & Cross-Language Consistency.

Covers:
1. 6-Dimensional Quality Scorecard (Execution, Intent, Factual, Calculation, Language, Task Completion).
2. Distinction between execution success and verified production readiness.
3. Canonical Cross-Language Consistency across 6 Indic languages (Kannada, Telugu, Tamil, Hindi, Hinglish, English).
4. Deterministic financial arithmetic and constraint adherence.
5. Statutory citations (FSSAI 2006, GHMC 1955, TS-bPASS).
"""
from __future__ import annotations

from unittest.mock import MagicMock
import pytest

from apps.llm.sarvam_eval import (
    CANONICAL_CROSS_LANGUAGE_BENCHMARK,
    STARTUP_INDIC_BENCHMARK,
    QualityScorecard,
    SarvamMultilingualEvaluator,
)
from apps.llm.types import ChatMessage, Completion, Usage


def test_six_dimensional_scorecard_distinction():
    """Confirms that low intent accuracy is classified as PRELIMINARY rather than false 100% production."""
    mock_provider = MagicMock()
    mock_provider.complete.return_value = Completion(
        text="This is an answer that generates text successfully but misses specific keywords.",
        provider="sarvam",
        model="sarvam-105b",
        usage=Usage(input_tokens=100, output_tokens=50),
    )

    evaluator = SarvamMultilingualEvaluator(provider=mock_provider)
    item = STARTUP_INDIC_BENCHMARK[0]
    result = evaluator.evaluate_item(item)

    # Execution was technically successful
    assert result.execution_success is True
    # But intent was low because keywords weren't matched
    assert result.scorecard.intent_accuracy < 0.50
    # Therefore, production tier CANNOT be MEETS_BENCHMARK_THRESHOLD
    assert result.production_tier in ("PRELIMINARY", "REMEDIATION_REQUIRED")
    assert result.scorecard.production_tier != "MEETS_BENCHMARK_THRESHOLD"


def test_canonical_cross_language_dataset_integrity():
    """Validates that all 6 languages test the exact same canonical cloud kitchen mission."""
    languages = [item.language for item in CANONICAL_CROSS_LANGUAGE_BENCHMARK]
    assert len(languages) == 6
    assert set(languages) == {"kn-IN", "te-IN", "ta-IN", "hi-IN", "hi-Latn", "en-IN"}

    for item in CANONICAL_CROSS_LANGUAGE_BENCHMARK:
        assert "₹5,00,000" in item.prompt
        assert "CapEx" in item.prompt
        assert "OpEx" in item.prompt
        assert "FSSAI" in item.prompt
        assert "GHMC" in item.prompt
        assert "90" in item.prompt


def test_cross_language_evaluation_with_statutory_and_calculation_parity():
    """Simulates multi-lingual run verifying mathematical and statutory consistency across all 6 scripts."""
    mock_provider = MagicMock()

    def mock_complete(messages, **kwargs):
        prompt = messages[-1].content
        # Return standardized answers across all 6 languages with exact math and laws
        if "ಹೈದರಾಬಾದ್" in prompt:
            text = "₹5,00,000 ಬಜೆಟ್: CapEx ₹1,50,000 (30%), OpEx ₹3,50,000 (70%). FSSAI ಮತ್ತು GHMC ಟ್ರೇಡ್ ಲೈಸೆನ್ಸ್. 90 ದಿನಗಳಲ್ಲಿ 422 ಆರ್ಡರ್‌ಗಳ ಬ್ರೇಕ್-ಈವನ್."
        elif "హైదరాబాద్" in prompt:
            text = "₹5,00,000 బడ్జెట్: CapEx ₹1,50,000 (30%), OpEx ₹3,50,000 (70%). FSSAI మరియు GHMC ట్రేడ్ లైసెన్స్. 90 రోజులలో 422 ఆర్డర్ల బ్రేక్-ఈవెన్."
        elif "ஹைதராபாத்" in prompt:
            text = "₹5,00,000 பட்ஜெட்: CapEx ₹1,50,000 (30%), OpEx ₹3,50,000 (70%). FSSAI மற்றும் GHMC வர்த்தக உரிமம். 90 நாட்களில் 422 ஆர்டர்கள் பிரேக்-ஈவன்."
        elif "हैदराबाद" in prompt:
            text = "₹5,00,000 बजट: CapEx ₹1,50,000 (30%), OpEx ₹3,50,000 (70%). FSSAI और GHMC ट्रेड लाइसेंस. 90 दिनों में 422 ऑर्डर पर ब्रेक-ईवन."
        elif "Hyderabad mein" in prompt:
            text = "₹5,00,000 budget: CapEx ₹1,50,000 (30%), OpEx ₹3,50,000 (70%). FSSAI aur GHMC trade license. 90 days mein 422 orders par break-even."
        else:
            text = "₹5,00,000 budget: CapEx ₹1,50,000 (30%), OpEx ₹3,50,000 (70%). FSSAI and GHMC trade license. 90-day plan targeting 422 orders break-even."

        return Completion(
            text=text,
            provider="sarvam",
            model="sarvam-105b",
            usage=Usage(input_tokens=100, output_tokens=80),
        )

    mock_provider.complete.side_effect = mock_complete
    evaluator = SarvamMultilingualEvaluator(provider=mock_provider)

    report = evaluator.run_benchmark(dataset=CANONICAL_CROSS_LANGUAGE_BENCHMARK)

    assert report.total_evals == 6
    assert report.pass_rate == 100.0
    assert report.meets_threshold_count == 6
    assert report.average_composite_score >= 85.0
    for res in report.results:
        assert res.scorecard.intent_accuracy >= 0.80
        assert res.scorecard.calculation_accuracy >= 0.80
        assert res.scorecard.language_quality >= 0.90
        assert res.production_tier == "MEETS_BENCHMARK_THRESHOLD"

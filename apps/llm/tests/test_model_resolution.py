"""Model resolution: which name actually gets sent.

This pins a real trap. `.env.example` shipped `LLM_FAST_MODEL=salaar-fast` — the
*placeholder's* model name — as an active value. Because a global tier model overrides
every provider's default, selecting Sarvam then sent `salaar-fast` to Sarvam and got a
400. A value no real provider could accept must be treated as unset.
"""
import pytest

from apps.llm.router import ModelRouter


def resolve(settings, *, provider, tier="fast", fake="fake", strong=None, sarvam=None):
    settings.LLM_TIERS = {
        "fast": {"provider": provider, "model": "salaar-fast"},
        "strong": {"provider": provider, "model": "salaar-strong"},
    }
    settings.LLM_PROVIDERS = {
        **settings.LLM_PROVIDERS,
        "sarvam": {**settings.LLM_PROVIDERS["sarvam"],
                   "api_key": "k",
                   "models": {"fast": sarvam or "sarvam-105b",
                              "strong": sarvam or "sarvam-105b"}},
    }
    if fake:
        settings.LLM_PROVIDERS["fake"] = {"kind": "fake",
                                          "models": {"fast": fake, "strong": strong or fake}}
    return ModelRouter().choose(tier)


@pytest.mark.django_db
def test_the_placeholder_model_is_never_sent_to_a_real_provider(settings):
    settings.LLM_FAST_MODEL = "salaar-fast"
    settings.LLM_STRONG_MODEL = "salaar-strong"
    # rebuild the provider table the way settings would, with the guard applied
    from config.settings.base import _global_or_none
    assert _global_or_none("salaar-fast") == ""
    assert _global_or_none("salaar-strong") == ""
    assert _global_or_none("my-real-model") == "my-real-model"


def test_a_real_provider_uses_its_own_default(settings):
    choice = resolve(settings, provider="sarvam")
    assert choice.provider == "sarvam"
    assert choice.model == "sarvam-105b"


def test_a_provider_specific_model_wins(settings):
    choice = resolve(settings, provider="sarvam", sarvam="sarvam-105b-conversations")
    assert choice.model == "sarvam-105b-conversations"


def test_the_fake_provider_keeps_its_own_names(settings):
    choice = resolve(settings, provider="fake", fake="salaar-fast")
    assert choice.provider == "fake"
    assert choice.model == "salaar-fast"

"""Build providers from settings and cache them per process."""
from __future__ import annotations

import logging

from django.conf import settings

from apps.llm.breaker import CircuitBreaker
from apps.llm.providers.anthropic import AnthropicProvider
from apps.llm.providers.fake import FakeProvider
from apps.llm.providers.openai import OpenAICompatibleProvider
from apps.llm.providers.sarvam import SarvamProvider

logger = logging.getLogger("salaar.llm")

_BREAKER = CircuitBreaker(threshold=5, reset_after=30.0)
_CACHE: dict[str, object] = {}

_KINDS = {
    "fake": FakeProvider,
    "openai": OpenAICompatibleProvider,
    "anthropic": AnthropicProvider,
    "sarvam": SarvamProvider,
}


def build_provider(name: str):
    config = settings.LLM_PROVIDERS.get(name)
    if config is None:
        raise KeyError(f"Unknown LLM provider '{name}'.")
    kind = config.get("kind", name)
    cls = _KINDS.get(kind)
    if cls is None:
        raise KeyError(f"Unknown LLM provider kind '{kind}'.")
    if cls is FakeProvider:
        return FakeProvider()
    return cls(
        api_key=config.get("api_key", ""),
        base_url=config.get("base_url", ""),
        timeout=settings.LLM_REQUEST_TIMEOUT,
        max_retries=settings.LLM_MAX_RETRIES,
        breaker=_BREAKER,
    )


def provider_is_usable(name: str) -> bool:
    config = settings.LLM_PROVIDERS.get(name)
    if not config:
        return False
    if config.get("kind") == "fake":
        return True
    return bool(config.get("api_key"))


def resolve_provider(name: str | None = None):
    """Return a provider, falling back to the fake one only when that is permitted."""
    wanted = name or settings.LLM_DEFAULT_PROVIDER
    if provider_is_usable(wanted):
        return get_provider(wanted)
    if not settings.LLM_ALLOW_FAKE_FALLBACK:
        raise RuntimeError(f"Provider '{wanted}' has no credentials and fallback is disabled.")
    logger.warning("provider unavailable; using fake provider", extra={"event": "llm_fallback"})
    return get_provider("fake")


def get_provider(name: str):
    if name not in _CACHE:
        _CACHE[name] = build_provider(name)
    return _CACHE[name]


def clear_cache() -> None:
    _CACHE.clear()

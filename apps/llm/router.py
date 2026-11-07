"""Model routing.

Picks a (provider, model) pair for a capability tier and runs the call inside a
token budget. If the preferred provider is not usable, it falls through an
ordered preference list rather than failing the request.
"""
from __future__ import annotations

import logging
from collections.abc import Iterator
from typing import Any

from django.conf import settings

from apps.llm.budget import Budget
from apps.llm.registry import get_provider, provider_is_usable
from apps.llm.types import ChatMessage, Completion, ModelChoice

logger = logging.getLogger("salaar.llm")


class ModelRouter:
    def __init__(self, budget: Budget | None = None, providers: dict | None = None) -> None:
        self.budget = budget
        self._providers = providers or {}

    def _get(self, name: str):
        """Injected providers win, so tests can assert on a specific instance."""
        if name in self._providers:
            return self._providers[name]
        return get_provider(name)

    # -- selection ---------------------------------------------------------
    def _tier_config(self, tier: str) -> dict[str, Any]:
        return settings.LLM_TIERS.get(tier) or settings.LLM_TIERS["fast"]

    def choose(self, tier: str, language: str = "en-IN", *, provider: str | None = None, model: str | None = None) -> ModelChoice:
        """Resolve a tier to a concrete provider + model, honouring availability and language."""
        if provider and model:
            if self._providers and provider not in self._providers:
                injected = next(iter(self._providers))
                return ModelChoice(provider=injected, model=model, tier=tier)
            return ModelChoice(provider=provider, model=model, tier=tier)

        is_indic = language in {
            "hi-IN", "hi", "te-IN", "te", "ta-IN", "ta", "kn-IN", "kn",
            "mr-IN", "mr", "bn-IN", "bn", "gu-IN", "gu", "ml-IN", "ml",
            "pa-IN", "pa", "or-IN", "or", "hi-Latn", "hinglish",
        }
        if is_indic:
            if "sarvam" in self._providers:
                model = "sarvam-105b" if tier in ("strong", "reasoning") else "sarvam-2b"
                return ModelChoice(provider="sarvam", model=model, tier=tier)
            if provider_is_usable("sarvam"):
                models = settings.LLM_PROVIDERS.get("sarvam", {}).get("models", {})
                model = models.get(tier, "sarvam-105b" if tier in ("strong", "reasoning") else "sarvam-2b")
                return ModelChoice(provider="sarvam", model=model, tier=tier)

        if self._providers:
            config = self._tier_config(tier)
            preferred = config.get("provider")
            if preferred in self._providers:
                return ModelChoice(provider=preferred, model=config.get("model", tier), tier=tier)
            first_injected = next(iter(self._providers))
            return ModelChoice(provider=first_injected, model=config.get("model", tier), tier=tier)

        config = self._tier_config(tier)
        preferred = config["provider"]
        candidates = [preferred, *settings.LLM_PROVIDER_PREFERENCE]
        for candidate in candidates:
            if provider_is_usable(candidate):
                models = settings.LLM_PROVIDERS.get(candidate, {}).get("models", {})
                model = models.get(tier, config.get("model", ""))
                return ModelChoice(provider=candidate, model=model, tier=tier)
        raise RuntimeError("No usable LLM provider is configured.")

    # -- calls -------------------------------------------------------------
    def complete(
        self,
        messages: list[ChatMessage],
        *,
        tier: str = "strong",
        language: str = "en-IN",
        provider: str | None = None,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        json_schema: dict[str, Any] | None = None,
        reasoning_effort: str | None = None,
    ) -> Completion:
        choice = self.choose(tier, language=language, provider=provider, model=model)
        chosen_provider = self._get(choice.provider)
        completion = chosen_provider.complete(
            messages,
            model=choice.model,
            temperature=temperature,
            max_tokens=max_tokens,
            json_schema=json_schema,
            reasoning_effort=reasoning_effort,
        )
        if self.budget is not None:
            self.budget.charge(completion.usage)
        logger.info(
            "completion",
            extra={
                "event": "llm_completion",
                "provider": choice.provider,
                "model": choice.model,
                "tier": tier,
                "tokens": completion.usage.total,
            },
        )
        return completion

    def stream(
        self,
        messages: list[ChatMessage],
        *,
        tier: str = "strong",
        language: str = "en-IN",
        provider: str | None = None,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1024,
        reasoning_effort: str | None = None,
    ) -> Iterator[str]:
        choice = self.choose(tier, language=language, provider=provider, model=model)
        chosen_provider = self._get(choice.provider)
        yield from chosen_provider.stream(
            messages,
            model=choice.model,
            temperature=temperature,
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
        )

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
from apps.llm.types import ChatMessage, Completion, ModelChoice, Usage
from apps.llm.usage import CallUsage, UsageRecord, measured_or_estimated

logger = logging.getLogger("salaar.llm")


class ModelRouter:
    def __init__(self, budget: Budget | None = None, providers: dict | None = None) -> None:
        self.budget = budget
        self._providers = providers or {}
        #: DEF-CC-018 (SIGN-15): every call this router makes, with the provider that SERVED it and its usage.
        #: The pipeline starts a fresh record per request; billing charges only its real-provider calls.
        self.usage = UsageRecord()

    def start_usage_record(self) -> UsageRecord:
        """Begin a fresh per-request record and return it."""
        self.usage = UsageRecord()
        return self.usage

    @staticmethod
    def _prompt_text(messages: list[ChatMessage]) -> str:
        return "\n".join(m.text_content for m in messages)

    @staticmethod
    def _reset_stream_usage(provider) -> None:
        # A provider that can read usage from its stream exposes it as `last_stream_usage` after the stream ends.
        if hasattr(provider, "last_stream_usage"):
            provider.last_stream_usage = None

    def _record(self, provider, model: str, messages: list[ChatMessage], output: str, reported: Usage | None,
                kind: str) -> None:
        served = getattr(provider, "name", "") or "unknown"
        tokens_in, tokens_out, basis = measured_or_estimated(
            reported_in=reported.input_tokens if reported else 0,
            reported_out=reported.output_tokens if reported else 0,
            prompt=self._prompt_text(messages), output=output)
        self.usage.add(CallUsage(provider=served, model=model, input_tokens=tokens_in,
                                 output_tokens=tokens_out, basis=basis, kind=kind))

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
        self._reset_stream_usage(chosen_provider)
        completion = chosen_provider.complete(
            messages,
            model=choice.model,
            temperature=temperature,
            max_tokens=max_tokens,
            json_schema=json_schema,
            reasoning_effort=reasoning_effort,
        )
        reported = completion.usage
        if not reported.total:
            # Collected from a stream (a streaming-only endpoint): the stream may have reported what the reply did not.
            reported = getattr(chosen_provider, "last_stream_usage", None) or reported
        self._record(chosen_provider, choice.model, messages, completion.text, reported, "complete")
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
        self._reset_stream_usage(chosen_provider)
        produced: list[str] = []
        upstream = chosen_provider.stream(
            messages,
            model=choice.model,
            temperature=temperature,
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
        )
        try:
            for chunk in upstream:
                produced.append(chunk)
                yield chunk
        except GeneratorExit:
            # Option A (SIGN-27, choice (i)): the founder stopped the answer. Close the provider's stream so the model
            # stops writing, and record what it had used - estimated, since no usage report arrives for a stream that
            # was cut short. A FAILED stream (an exception) is still never recorded (DEF-CC-018, unchanged).
            close = getattr(upstream, "close", None)
            if close is not None:
                close()
            self._record(chosen_provider, choice.model, messages, "".join(produced), None, "stream")
            raise
        # A completed stream is recorded with the provider's own counts where it sent them.
        self._record(chosen_provider, choice.model, messages, "".join(produced),
                     getattr(chosen_provider, "last_stream_usage", None), "stream")

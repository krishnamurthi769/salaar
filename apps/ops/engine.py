"""What the engine is made of.

The interface should be able to say which model is answering, which tier it used,
which specialists are on the roster and which capabilities are switched on. That is
information the product should not make the user guess at.
"""
from __future__ import annotations

from django.conf import settings


def agent_roster() -> list[dict]:
    from apps.agents.workers import WORKERS

    roster = [
        {"name": "coordinator", "role": "Coordinator",
         "focus": "breaks the goal into work and decides who does what.", "tools": []},
    ]
    roster += [
        {"name": spec.name, "role": spec.role, "focus": spec.focus, "tools": list(spec.tools)}
        for spec in WORKERS.values()
    ]
    roster.append({"name": "critic", "role": "Critic",
                   "focus": "verifies the work and sends it back if it does not hold up.",
                   "tools": []})
    return roster


def engine_report() -> dict:
    from apps.llm.router import ModelRouter

    router = ModelRouter()
    tiers = {}
    for tier in ("fast", "strong"):
        try:
            choice = router.choose(tier)
            tiers[tier] = {"provider": choice.provider, "model": choice.model}
        except Exception:  # noqa: BLE001 - a missing provider is reported, not fatal
            tiers[tier] = {"provider": "unavailable", "model": ""}

    real_providers = sorted(
        name for name, cfg in settings.LLM_PROVIDERS.items()
        if cfg.get("kind") != "fake" and cfg.get("api_key")
    )
    return {
        "providers_configured": real_providers,
        "tiers": tiers,
        "using_fake_model": not real_providers and settings.LLM_ALLOW_FAKE_FALLBACK,
        "capabilities": {
            "agents": settings.AGENTS_ENABLED,
            "retrieval": True,
            "metering": settings.METERING_ENABLED,
            "verification": settings.OUTPUT_VERIFICATION_ENABLED,
            "live_sources": len(settings.KNOWLEDGE_SOURCES),
        },
        "objectives": {
            "p95_latency_ms": settings.SLO_P95_LATENCY_MS,
            "error_rate": settings.SLO_ERROR_RATE,
            "faithfulness_target": settings.OUTPUT_FAITHFULNESS_TARGET,
        },
        "agents": agent_roster(),
    }

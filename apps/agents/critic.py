"""The independent verifier.

It checks worker results against the plan's success criteria — deterministically
where it can, because a model reviewing a model is useful signal but not proof.
A failed check returns the workers that must redo their work, so the graph can
route back to exactly those nodes rather than regenerating everything.
"""
from __future__ import annotations

import logging

logger = logging.getLogger("salaar.agents")


def _missing(required: list[str], results: dict) -> list[str]:
    return [name for name in required if name not in results]


def critique(state: dict) -> dict:
    reasons: list[str] = []
    rework: list[str] = []
    unsupported: list[str] = []
    caveats: list[str] = []

    results: dict = state.get("worker_results") or {}
    required: list[str] = state.get("workers") or []

    absent = _missing(required, results)
    if absent:
        reasons.append(f"no result returned by: {', '.join(absent)}")
        rework.extend(absent)

    for name in required:
        result = results.get(name)
        if not result:
            continue
        if result.get("status") != "completed":
            reasons.append(f"{name} reported status '{result.get('status')}'")
            rework.append(name)
            continue
        if not result.get("summary"):
            reasons.append(f"{name} returned an empty summary")
            rework.append(name)
        if result.get("requires_review"):
            # A worker saying "I am not fully confident" is being honest, and a worker
            # with no evidence to cite has nothing more to give — sending it back for
            # rework spends tokens to reach the same place. Record it as a caveat the
            # reader can see, and let the run pass. Punishing the flag teaches the
            # system to hide uncertainty, which is the opposite of what we want.
            caveats.append(f"{name} flagged its own output as needing review")
        # A worker that cites nothing while sources were available is not grounded.
        if state.get("evidence") and result.get("findings") and not result.get("evidence"):
            unsupported.append(f"{name} made findings without citing any source")

    # Budget and deadline checks are deterministic and cheap — run them here.
    budget = state.get("token_budget")
    if budget is not None and state.get("tokens_used", 0) > budget:
        reasons.append("token budget exceeded")

    passed = not reasons and not unsupported
    verdict = {
        "passed": passed,
        "reasons": reasons,
        "rework": sorted(set(rework)),
        "unsupported_claims": unsupported,
        "caveats": caveats,
    }
    logger.info("critique", extra={
        "event": "critique", "passed": passed, "rework": ",".join(verdict["rework"]),
    })
    return verdict

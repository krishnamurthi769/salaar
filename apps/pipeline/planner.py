"""Turn an intent into an execution plan. The plan is data, not a side effect."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from apps.agents.assignments import DELIVERABLE_AGENTS
from apps.agents.workers import WORKERS
from apps.pipeline.intent import Intent

Mode = Literal["answer", "clarify", "refuse"]

# The mapping lives in apps.agents.assignments so the workers can use it too (DEF-CC-001);
# it cannot live here, because this module imports apps.agents.workers.
_DELIVERABLE_AGENTS = DELIVERABLE_AGENTS

_AGENT_ALIASES = {
    "research": "retrieval",
    "retrieval": "retrieval",
    "finance": "analysis",
    "analysis": "analysis",
    "strategy": "strategy",
    "marketing": "marketing",
    "legal": "legal",
    "compliance": "legal",
    "legal_compliance": "legal",
    "operations": "operations",
    "product": "product",
    "roadmap": "product",
    "product_roadmap": "product",
    "critic": "critic",
    "coordinator": "coordinator",
}


@dataclass
class Plan:
    mode: Mode
    tier: str
    retrieval: bool
    agents: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    max_tokens: int = 1024
    reason: str = ""
    depth: str = "standard"


#: How deep an answer should go. Each is a real difference in budget and in what the
#: writer is asked to do — not a cosmetic label.
DEPTHS = {
    # A straight answer. Someone on a phone in a shop wants this.
    "quick": {"max_tokens": 900, "tier": "fast", "directive": (
        "Give the shortest answer that is still complete: two or three short paragraphs, "
        "or a few bullets. No headings, no visuals. Lead with the answer itself.")},
    # The default. Structured, with one visual where it helps.
    "standard": {"max_tokens": None, "tier": None, "directive": ""},
    # The full working. For someone who will act on it or has to defend it.
    "deep": {"max_tokens": 4000, "tier": "strong", "directive": (
        "Go deep. Cover the reasoning, the numbers behind it, the assumptions you are "
        "making, and what would change the answer. Use headings, bullets, and one or two "
        "visual blocks. Someone should be able to defend this decision after reading it.")},
    # DEF-CC-041: one fact from an attached document ("What's my monthly rent?"). Chosen by the pipeline, never
    # over a depth the founder picked. It overrides the general template, which once turned a rent lookup into a
    # report with a made-up total that the gate rightly blocked, leaving the founder with no answer at all.
    "lookup": {"max_tokens": 400, "tier": None, "directive": (
        "Answer only the question asked, from the attached document. Give the figure or fact exactly as the "
        "document states it, and name the page. Do not add totals, estimates, advice, headings, visual blocks or "
        "a 'Do this next' line unless the founder asked for them. If the document does not answer the question, "
        "say so in one sentence and stop. This overrides the general structure rules above.")},
    # What could go wrong. The question people ask second.
    "risks": {"max_tokens": 2200, "tier": "strong", "directive": (
        "Focus only on what could go wrong: the three or four risks that would actually "
        "hurt, how likely each is, what the early warning sign looks like, and what to do "
        "about it. Use a table with columns Risk, Likelihood, Early sign, What to do. "
        "Do not re-explain the idea.")},
}


def build_plan(intent: Intent, *, max_tokens: int, mode: Mode = "answer",
               only_agents: list[str] | None = None, depth: str | None = None) -> Plan:
    """Build a plan. `only_agents` overrides the keyword choice — the user asked for a
    named specialist, so the planner should not second-guess them."""
    if intent.social:
        return Plan(mode="greet", tier="fast", retrieval=False, max_tokens=256,
                    reason="An opener with no task attached.")

    if mode == "clarify":
        return Plan(mode="clarify", tier="fast", retrieval=False, max_tokens=256,
                    reason="Intent is missing details the plan depends on.")

    agents = sorted({_DELIVERABLE_AGENTS[d] for d in intent.deliverables if d in _DELIVERABLE_AGENTS})
    complex_request = len(intent.deliverables) >= 2 or intent.budget_inr is not None

    named = False
    if only_agents:
        resolved = []
        for name in only_agents:
            cleaned = str(name).lower().strip()
            mapped = _AGENT_ALIASES.get(cleaned, cleaned)
            if mapped in WORKERS or mapped in _DELIVERABLE_AGENTS.values():
                resolved.append(mapped)
        if resolved:
            agents = resolved
            complex_request = True   # an explicit assignment is a deliberate, bigger ask
            named = True

    chosen = DEPTHS.get(depth or "standard", DEPTHS["standard"])
    if chosen["max_tokens"]:
        max_tokens = chosen["max_tokens"]
    if chosen["tier"]:
        complex_request = chosen["tier"] == "strong"

    return Plan(
        mode="answer",
        # Record the depth we actually used, not the one we were handed — an unknown
        # value falls back to standard and the plan should say so.
        depth=depth if depth in DEPTHS else "standard",
        tier="strong" if complex_request else "fast",
        retrieval=True,
        agents=agents or ["retrieval"],
        tools=["calculator"] if "cost_model" in intent.deliverables else [],
        max_tokens=max_tokens,
        # Command Centre item 3 (SIGN-23): a founder reads this under the timeline, labelled "SALAAR's planner:".
        # Plain English only; the list of what can appear is tests/test_cc_item3_plan_reasons.py (ON_SCREEN).
        reason=("You named these specialists." if named
                else "You asked for several things or gave a budget, so SALAAR prepared a fuller answer."
                if complex_request
                else "This is one clear question, so a focused answer is enough."),
    )

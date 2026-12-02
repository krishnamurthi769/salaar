"""Which specialist does which part of a founder's request (DEF-CC-001).

Every specialist used to receive the founder's whole request as its goal. On a mixed request
("market analysis, cost model and a 90-day plan") each one judged the whole thing to be
outside its job and declined, so no specialist did the work it was selected for (run 779f4ca5).
Each now receives a task of its own, derived from the deliverables the intent recorded.

This module imports nothing from the app. It exists because the planner, which decides which
agents run, imports `apps.agents.workers`; the workers cannot import the planner back without
a circular import, so the mapping both of them need lives here.
"""
from __future__ import annotations

#: Which worker produces each deliverable. The planner selects agents from this mapping, so
#: it is the single source of truth for both "who runs" and "what each one is asked to do".
DELIVERABLE_AGENTS: dict[str, str] = {
    "market_analysis": "retrieval",
    "competitor_analysis": "retrieval",
    "cost_model": "analysis",
    "risk_assessment": "analysis",
    "ninety_day_plan": "strategy",
    "funding_plan": "strategy",
    "go_to_market": "marketing",
    "legal_compliance": "legal",
    "operations": "operations",
    "product_roadmap": "product",
    "pitch_deck": "strategy",          # DEF-CC-075
}

#: The instruction a worker receives for each deliverable it owns.
TASK_LINES: dict[str, str] = {
    "market_analysis": "Assess the market: who buys, how much demand there is, and how it is changing.",
    "competitor_analysis": "Identify the competitors and how each competes on price, product and reach.",
    "cost_model": ("Build the cost model: one-time setup costs, monthly running costs and runway, "
                   "within the stated budget."),
    "risk_assessment": "Assess the main financial and execution risks, and what would reduce each.",
    "ninety_day_plan": ("Lay out the 90-day plan: what happens in each month, in order, with a "
                        "measurable milestone for each."),
    "funding_plan": "Set out the funding plan: how much is needed, when, and from which sources.",
    "go_to_market": ("Set out the go-to-market: the first customers, the channels that reach them, "
                     "and what acquiring them costs."),
    "legal_compliance": ("List the registrations, licences and compliance obligations this business "
                         "needs, and when each is due."),
    "operations": "Set out the operations: suppliers, logistics, staffing and the processes needed to deliver.",
    "product_roadmap": "Lay out the product roadmap: the features in release order, with a success measure for each.",
    "pitch_deck": ("Structure the pitch deck slide by slide: each slide's title and the one point it must make, "
                   "using what the person has said about their own idea; mark what they still need to supply."),
}

FALLBACK_TASK = "Contribute what the {role} adds to the founder's request below."


def tasks_for(worker: str, deliverables: list[str] | None) -> list[str]:
    """The task lines for `worker`, in the order the deliverables were requested.

    Empty when none of the deliverables belongs to this worker; the caller then uses
    FALLBACK_TASK (a worker chosen by an @mention, or by the planner's default).
    """
    lines: list[str] = []
    for deliverable in deliverables or []:
        if DELIVERABLE_AGENTS.get(deliverable) == worker and deliverable in TASK_LINES:
            line = TASK_LINES[deliverable]
            if line not in lines:
                lines.append(line)
    return lines

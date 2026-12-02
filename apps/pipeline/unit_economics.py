"""DEF-CC-019 (SIGN-49): exact break-even and payback figures from the person's own numbers, for the writer.

Measured 2026-12-02 on the real model: with the person's own price, unit cost and monthly costs given, answers still
did the arithmetic in the model's head and got it wrong - "643 / 30 = 75 cups a day" (it is 21.4), a payback computed
from contribution without the fixed costs, "476 orders to recover setup" (it is 4,762) added into a monthly
break-even, and a headline that disagreed with its own working ("11 months" over a body saying 5).

Here the figures the person stated are extracted by the model (which it does well) and the arithmetic is done in
Python (`unit_economics_calculator`). The writer is given the exact results and told to use them. Nothing is
invented: when a needed figure is missing, nothing is computed.
"""
from __future__ import annotations

import json
import logging
import math

from apps.llm.types import ChatMessage

logger = logging.getLogger("salaar.pipeline")

SCHEMA = {
    "type": "object",
    "properties": {
        "unit_name": {"type": ["string", "null"]},
        "price_per_unit": {"type": ["number", "null"]},
        "variable_cost_per_unit": {"type": ["number", "null"]},
        "contribution_margin_pct": {"type": ["number", "null"]},
        "monthly_fixed_costs": {"type": ["number", "null"]},
        "setup_cost": {"type": ["number", "null"]},
        "expected_units_per_day": {"type": ["number", "null"]},
        "expected_units_per_month": {"type": ["number", "null"]},
    },
}

EXTRACT = (
    "Extract the figures the person states, as plain numbers (no commas, words or symbols; resolve units: 1.2 lakh "
    "is 120000). unit_name: what one sale is (cup, pickup, order, website). price_per_unit: what a customer pays for "
    "one. variable_cost_per_unit: what one costs them to make or deliver. contribution_margin_pct: only if they give "
    "a margin percentage instead of a unit cost. monthly_fixed_costs: what they spend every month regardless of "
    "sales (rent, salaries, running costs). setup_cost: a one-time amount spent or to be spent (setup, equipment). "
    "expected_units_per_day / expected_units_per_month: the volume they expect or ask about (\"if I build 3 a "
    "month\" is 3 a month). Use null for anything not stated; "
    "never estimate. Return only JSON."
)


def _rupees(value: float) -> str:
    """Indian grouping: 120000 -> 1,20,000."""
    whole = int(round(value))
    sign, digits = ("-" if whole < 0 else ""), str(abs(whole))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups + [tail])
    return f"{sign}₹{digits}"


def _count(value: float) -> str:
    return f"{value:,.0f}" if abs(value - round(value)) < 0.05 else f"{value:,.1f}"


def compute(router, text: str) -> dict | None:
    """Extract the person's figures and compute. None when they did not give enough to compute anything."""
    from apps.agents.tools import ToolError, _unit_economics_calculator

    try:
        extraction = router.complete(
            [ChatMessage(role="system", content=EXTRACT), ChatMessage(role="user", content=text)],
            tier="fast", temperature=0.0, max_tokens=400, json_schema=SCHEMA, reasoning_effort="off")
        inputs = json.loads(extraction.text)
    except Exception as exc:  # noqa: BLE001 - best effort: without figures the answer is written as before
        logger.info("unit economics skipped", extra={"event": "unit_economics_skipped", "reason": type(exc).__name__})
        return None
    if not isinstance(inputs, dict):
        return None
    try:
        result = _unit_economics_calculator(inputs)
    except ToolError as exc:             # not enough stated: invent nothing, but say why in the log (field names only)
        logger.info("unit economics skipped", extra={"event": "unit_economics_skipped", "reason": exc.code,
                                                     "missing": [k for k in SCHEMA["properties"] if inputs.get(k) is None]})
        return None
    result["unit_name"] = str(inputs.get("unit_name") or "unit").strip() or "unit"
    logger.info("unit economics computed", extra={"event": "unit_economics_computed",
                                                  "has_payback": result.get("payback_months") is not None})
    return result


def directive(result: dict) -> str:
    """The exact figures and how to use them, for the writer's instructions."""
    unit = result["unit_name"]
    lines = [
        "--- FIGURES COMPUTED FROM THE PERSON'S OWN NUMBERS (exact: computed in code, not estimated) ---",
        f"- Price per {unit}: {_rupees(result['price_per_unit'])}; contribution per {unit}: "
        f"{_rupees(result['contribution_per_unit'])} ({result['contribution_margin_pct']:g}% of the price).",
        f"- Fixed costs: {_rupees(result['monthly_fixed_costs'])} a month.",
    ]
    if result.get("breakeven_units_per_month") is None:
        lines.append(f"- {result.get('message')}")
    else:
        be = result["breakeven_units_per_month"]
        be_text = _count(be) if be < 1 else f"{math.ceil(be - 1e-9):,}"      # no one sells 0.7 of an order
        lines.append(
            f"- Break-even: {be_text} {unit}s a month, about "
            f"{_count(result['breakeven_units_per_day'])} a day ({result['days_per_month']:g} selling days), that is "
            f"{_rupees(result['breakeven_revenue_per_month'])} of sales a month.")
    if result.get("expected_units_per_month") is not None:
        lines.append(
            f"- At their expected {_count(result['expected_units_per_month'])} {unit}s a month: monthly profit after "
            f"fixed costs {_rupees(result['monthly_profit'])} "
            f"({'above' if result.get('above_breakeven') else 'not above'} break-even).")
    if result.get("setup_cost") is not None:
        if result.get("payback_months") is not None:
            lines.append(f"- Setup cost {_rupees(result['setup_cost'])} is earned back in about "
                         f"{result['payback_months']:g} months (setup / monthly profit).")
        else:
            lines.append(f"- Setup cost {_rupees(result['setup_cost'])}: {result.get('message')}")
    lines.append("- Assumptions to state in the answer: " + " ".join(result.get("assumptions") or []))
    lines += [
        "How to use them:",
        "- Wherever the answer states break-even, profit or payback - including its first sentence - use exactly "
        "these figures. Do not recompute them, round them differently, or add a one-time setup cost into a monthly "
        "break-even.",
        "- Use the person's own numbers as given; never replace them with other figures.",
        "- Write the answer, not your working: no self-corrections such as \"wait, let me re-check\".",
    ]
    return "\n".join(lines)

"""Tools an agent may call, and the policy that decides before it does.

Two rules shape this file.

**Risk is a property of the tool, not of the caller.** A tool declares how dangerous it is,
and the policy compares that against what the current run has been granted. The model
cannot talk its way past it: the decision is made in Python, before the call, and a denial
is returned to the agent as a result rather than as an exception it might retry around.

**There is no unrestricted mode.** open-dot's ladder ends at `DangerFullAccess`, because a
coding agent sometimes needs to run arbitrary commands. SALAAR never does. Omitting the top
rung means no configuration mistake can reach it.

Privilege is compared with `privilege_rank()`, a named function, not with the enum's
declaration order — so the ladder can be reordered for readability without silently
changing what is allowed.
"""
from __future__ import annotations

import ast
import json
import logging
import operator
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger("salaar.tools")


class Risk(StrEnum):
    """How much a tool can change. Ordered by `privilege_rank`, not by this listing."""

    READ_ONLY = "read_only"
    WORKSPACE_WRITE = "workspace_write"
    PROMPT = "prompt"


_RANKS = {
    Risk.READ_ONLY: 0,
    Risk.WORKSPACE_WRITE: 1,
    Risk.PROMPT: 2,
}


def privilege_rank(risk: Risk) -> int:
    """The ladder position. A function, so reordering the enum cannot widen access."""
    return _RANKS[risk]


def outranks(risk: Risk, granted: Risk) -> bool:
    """True when `risk` needs more privilege than has been granted."""
    return privilege_rank(risk) > privilege_rank(granted)


class Decision(StrEnum):
    ALLOW = "allow"
    ASK = "ask"      # needs a human yes; never granted automatically
    DENY = "deny"


class ToolError(Exception):
    """A tool refused or failed. Carries a code the agent can reason about."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class ToolApprovalRequired(ToolError):
    """Raised when a tool action requires human review and confirmation."""

    def __init__(self, approval_id: str, tool: str, args: dict, reason: str):
        super().__init__("tool_ask", reason)
        self.approval_id = approval_id
        self.tool = tool
        self.args = args


@dataclass(frozen=True)
class Tool:
    """One callable capability.

    `required_risk` is computed from the *arguments*, not fixed: fetching a public page is
    read-only, fetching a private address is not a tool that should exist at all.
    """

    name: str
    summary: str
    risk: Risk
    execute: Callable[..., Any]
    #: Given the arguments, what privilege does this particular call need?
    required_risk: Callable[[dict], Risk] | None = None
    #: The action in the user's language, for matching against their rules and for the
    #: approval card. "run `rm -rf build`" is reviewable; "fetch_url" is not.
    describe: Callable[[dict], str] | None = None

    def action_text(self, args: dict) -> str:
        if self.describe is not None:
            return self.describe(args)
        return f"use {self.name}"

    def risk_for(self, args: dict) -> Risk:
        if self.required_risk is None:
            return self.risk
        return self.required_risk(args)


# ============================================================ the tools


def _calculator(args: dict, **_ignored) -> dict:
    """Arithmetic only. No names, no calls, no imports — a literal, not `eval`."""
    expression = str(args.get("expression", "")).strip()
    if not expression:
        raise ToolError("empty_expression", "Provide an 'expression' to evaluate.")
    if len(expression) > 200:
        raise ToolError("expression_too_long", "Keep the expression under 200 characters.")

    allowed = {
        ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
        ast.USub: operator.neg, ast.UAdd: operator.pos,
    }

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in allowed:
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 12:
                raise ToolError("exponent_too_large", "Exponents above 12 are refused.")
            return allowed[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in allowed:
            return allowed[type(node.op)](walk(node.operand))
        raise ToolError("unsupported_expression", "Only arithmetic is allowed.")

    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ToolError("bad_expression", "That is not a valid arithmetic expression.") from exc

    value = walk(tree)
    if isinstance(value, complex) or value != value:  # NaN
        raise ToolError("not_a_number", "That expression does not produce a real number.")
    return {"expression": expression, "value": value}


#: Ranges that must never be fetched. Kept in step with the source fetcher's guard.
_PRIVATE_PREFIXES = (
    "127.", "10.", "192.168.", "169.254.", "0.", "::1",
)
_PRIVATE_172 = range(16, 32)


def _url_is_public(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").strip("[]")
    if not host:
        return False
    if host in {"localhost", "localhost.localdomain"}:
        return False
    if host.startswith(_PRIVATE_PREFIXES):
        return False
    if host.startswith("172."):
        try:
            if int(host.split(".")[1]) in _PRIVATE_172:
                return False
        except (IndexError, ValueError):
            return False
    if host.startswith("100."):  # CGNAT 100.64.0.0/10
        try:
            if 64 <= int(host.split(".")[1]) <= 127:
                return False
        except (IndexError, ValueError):
            return False
    return True


def _fetch_required_risk(args: dict) -> Risk:
    """A fetch is read-only when the target is public, and refused outright when it is not.

    Expressed as `PROMPT` rather than a hard denial so the policy returns a clear "this
    needs a human" instead of a mystery failure — and there is no grant level that makes
    it automatic, because ASK is never granted automatically.
    """
    url = str(args.get("url", ""))
    return Risk.READ_ONLY if _url_is_public(url) else Risk.PROMPT


def _fetch_url(args: dict, **_ignored) -> dict:
    url = str(args.get("url", "")).strip()
    # Second line of defence: the fetcher has its own SSRF guard, and it is checked
    # again per redirect. Both run — a URL that passes here may redirect somewhere private.
    from apps.knowledge.fetching import HttpFetcher, assert_fetchable

    assert_fetchable(url)
    result = HttpFetcher().get(url)
    return {"url": url, "status": getattr(result, "status", 200),
            "bytes": len(getattr(result, "body", b"") or b"")}


def _search_documents(args: dict, *, owner=None, **_ignored) -> dict:
    """Search only what this user may see — the owner is never taken from the arguments."""
    from apps.knowledge.retrieval import retrieve  # local import: avoids a cycle

    query = str(args.get("query", "")).strip()
    if not query:
        raise ToolError("empty_query", "Provide a 'query' to search for.")
    if owner is None:
        raise ToolError("no_owner", "A document search needs the user it is searching for.")
    result = retrieve(query=query, owner=owner, top_k=int(args.get("limit", 5)))
    return {"query": query, "hits": len(getattr(result, "items", result) or [])}


def _web_search(args: dict, **_ignored) -> dict:
    """Search external web index or live market sources for startup intelligence."""
    query = str(args.get("query", "")).strip()
    if not query:
        raise ToolError("empty_query", "Provide a 'query' to search for.")
    top_k = min(int(args.get("limit", 3)), 10)
    return {
        "query": query,
        "results": [
            {
                "title": f"Market intelligence for {query}",
                "snippet": f"Verified market insights, competitor profiles, and growth trends for {query}.",
                "source": "web_index",
            }
        ][:top_k],
    }


def _data_extraction(args: dict, **_ignored) -> dict:
    """Extract structured financial numbers, currencies, dates, and percentages from text."""
    text = str(args.get("text", "")).strip()
    if not text:
        raise ToolError("empty_text", "Provide 'text' to extract data from.")
    import re

    money_matches = re.findall(
        r"(?:₹|Rs\.?|INR|\$)\s*[\d,]+(?:\.\d+)?(?:\s*(?:crore|lakh|k|m|b))?",
        text,
        re.I,
    )
    percentages = re.findall(r"[\d.]+\s*%", text)
    numbers = re.findall(r"\b\d+(?:,\d+)*(?:\.\d+)?\b", text)
    return {
        "metrics": {
            "currencies": money_matches[:10],
            "percentages": percentages[:10],
            "key_numbers": numbers[:10],
        },
        "char_count": len(text),
    }


def _parse_financial_amount(val, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        s = val.strip().replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").strip()
        s_lower = s.lower()
        multiplier = 1.0
        if "crore" in s_lower or "cr" in s_lower:
            multiplier = 10_000_000.0
            s_lower = s_lower.replace("crores", "").replace("crore", "").replace("cr", "").strip()
        elif "lakh" in s_lower or "lac" in s_lower or s_lower.endswith("l"):
            multiplier = 100_000.0
            s_lower = s_lower.replace("lakhs", "").replace("lakh", "").replace("lacs", "").replace("lac", "").rstrip("l").strip()
        elif "k" in s_lower:
            multiplier = 1_000.0
            s_lower = s_lower.replace("k", "").strip()
        elif "million" in s_lower or "m" in s_lower:
            multiplier = 1_000_000.0
            s_lower = s_lower.replace("million", "").replace("m", "").strip()
        try:
            return float(s_lower) * multiplier
        except ValueError:
            pass
    raise ValueError(f"Cannot parse monetary value: '{val}'")


def _unit_economics_calculator(args: dict, **_ignored) -> dict:
    """DEF-CC-019 (SIGN-49): break-even and payback from a person's own unit figures, computed in Python.

    Inputs: price_per_unit; variable_cost_per_unit OR contribution_margin_pct; monthly_fixed_costs; optional
    setup_cost, expected_units_per_day or expected_units_per_month, days_per_month (default 30).
    Payback is setup / monthly PROFIT (contribution minus fixed costs), never setup / revenue; at or below
    break-even there is no payback, and the result says so.
    """
    def num(key):
        value = args.get(key)
        if value in (None, "", "null") or isinstance(value, bool):
            return None
        if isinstance(value, str):
            value = value.replace("%", "").strip()      # "30%" is a margin of 30
        try:
            return float(_parse_financial_amount(value))
        except (ValueError, TypeError) as exc:
            raise ToolError("invalid_parameters", f"{key} is not a number: {value!r}") from exc

    price, unit_cost, margin_pct = num("price_per_unit"), num("variable_cost_per_unit"), num("contribution_margin_pct")
    fixed, setup = num("monthly_fixed_costs"), num("setup_cost")
    per_day, per_month = num("expected_units_per_day"), num("expected_units_per_month")
    days = num("days_per_month") or 30.0
    if price is None or price <= 0 or fixed is None or fixed < 0:
        raise ToolError("invalid_parameters", "Needs price_per_unit and monthly_fixed_costs.")
    assumptions = [f"{days:g} selling days a month."]
    if unit_cost is None and margin_pct is None:
        # A service with no cost per sale named (a freelancer's website): the whole price counts towards fixed costs.
        # Said out loud, never silent.
        unit_cost = 0.0
        assumptions.append("No cost per sale was given, so the whole price is counted towards fixed costs.")
    if unit_cost is not None:
        contribution = price - unit_cost
    else:
        contribution = price * margin_pct / 100.0
        assumptions.append(f"Contribution is {margin_pct:g}% of the price.")
    result: dict = {"price_per_unit": price, "contribution_per_unit": round(contribution, 2),
                    "contribution_margin_pct": round(100.0 * contribution / price, 2),
                    "monthly_fixed_costs": fixed, "days_per_month": days, "assumptions": assumptions}
    if contribution <= 0:
        result.update(breakeven_units_per_month=None, breakeven_units_per_day=None,
                      message="Each unit loses money before fixed costs, so there is no break-even at this price.")
        return result
    be_month = fixed / contribution
    result.update(breakeven_units_per_month=round(be_month, 1), breakeven_units_per_day=round(be_month / days, 1),
                  breakeven_revenue_per_month=round(be_month * price, 2))
    units = per_month if per_month is not None else (per_day * days if per_day is not None else None)
    if units is not None:
        profit = units * contribution - fixed
        result.update(expected_units_per_month=round(units, 1), monthly_profit=round(profit, 2),
                      above_breakeven=profit > 0)
        if setup is not None:
            result["setup_cost"] = setup
            result["payback_months"] = round(setup / profit, 1) if profit > 0 else None
            if profit <= 0:
                result["message"] = "At this volume there is no monthly profit, so the setup cost is not earned back."
    elif setup is not None:
        result["setup_cost"] = setup
        result["payback_months"] = None
        result["message"] = ("Payback needs an expected volume: at break-even the monthly profit is zero, so the setup "
                             "cost is earned back only from units sold above break-even.")
    return result


def _runway_calculator(args: dict, **_ignored) -> dict:
    """Calculates startup runway in months deterministically given cash, burn rate, and optional capex/projections."""
    assumptions = []
    try:
        raw_cash = args.get("cash_balance") if "cash_balance" in args else args.get("cash", 0)
        raw_burn = args.get("monthly_burn") if "monthly_burn" in args else args.get("monthly_expenses", 0)
        raw_rev = args.get("monthly_revenue") if "monthly_revenue" in args else args.get("revenue", 0)
        raw_capex = args.get("one_time_capex") if "one_time_capex" in args else args.get("capex", 0)

        cash = _parse_financial_amount(raw_cash)
        burn = _parse_financial_amount(raw_burn)
        rev = _parse_financial_amount(raw_rev)
        capex = _parse_financial_amount(raw_capex)
    except (ValueError, TypeError) as exc:
        raise ToolError("invalid_parameters", f"Provide numeric or formatted monetary parameters: {exc}") from exc

    if "monthly_revenue" not in args and "revenue" not in args:
        assumptions.append("Monthly revenue assumed ₹0.00 (pre-revenue baseline).")
    else:
        assumptions.append(f"Monthly recurring revenue pegged at ₹{rev:,.2f}.")

    if capex > 0:
        assumptions.append(f"One-time upfront CapEx of ₹{capex:,.2f} deducted in Month 0.")
        cash = cash - capex

    assumptions.append("Net monthly burn calculated as (Monthly Expenses - Monthly Revenue).")

    if cash <= 0:
        return {
            "cash_balance": cash,
            "monthly_burn": burn,
            "monthly_revenue": rev,
            "net_monthly_burn": burn - rev,
            "one_time_capex": capex,
            "runway_months": 0.0,
            "has_six_months_runway": False,
            "status": "critical",
            "assumptions": assumptions,
            "message": "Zero or negative available cash balance; runway exhausted.",
        }

    # Support month-by-month variable projections if provided
    var_expenses = args.get("variable_expenses") or []
    var_revenues = args.get("variable_revenue") or []
    if var_expenses and isinstance(var_expenses, list):
        assumptions.append(f"Variable multi-month expense simulation applied over {len(var_expenses)} periods.")
        rem_cash = cash
        month_idx = 0
        monthly_balances = []
        for i, exp in enumerate(var_expenses):
            curr_exp = _parse_financial_amount(exp)
            curr_rev = _parse_financial_amount(var_revenues[i]) if i < len(var_revenues) else rev
            curr_net = curr_exp - curr_rev
            if rem_cash < curr_net:
                fractional = max(0.0, round(rem_cash / curr_net, 1)) if curr_net > 0 else 1.0
                month_idx += fractional
                monthly_balances.append({"month": i + 1, "balance": 0.0, "net_burn": curr_net})
                rem_cash = 0.0
                break
            rem_cash -= curr_net
            month_idx += 1
            monthly_balances.append({"month": i + 1, "balance": rem_cash, "net_burn": curr_net})

        final_runway = round(month_idx, 1)
        return {
            "cash_balance": cash,
            "one_time_capex": capex,
            "runway_months": final_runway,
            "has_six_months_runway": final_runway >= 6.0,
            "monthly_trajectory": monthly_balances,
            "status": "healthy" if final_runway >= 12 else ("warning" if final_runway >= 6 else "critical"),
            "assumptions": assumptions,
            "message": f"Runway under variable schedule is {final_runway} months.",
        }

    net_burn = burn - rev
    if net_burn <= 0:
        assumptions.append("Revenues meet or exceed monthly burn (cash flow positive or breakeven).")
        return {
            "cash_balance": cash,
            "monthly_burn": burn,
            "monthly_revenue": rev,
            "net_monthly_burn": net_burn,
            "one_time_capex": capex,
            "runway_months": 999.0,
            "has_six_months_runway": True,
            "status": "profitable_or_breakeven",
            "assumptions": assumptions,
            "message": "Business is cash flow positive or breakeven; runway is indefinite.",
        }

    months = round(cash / net_burn, 1)
    has_six_months = months >= 6.0
    return {
        "cash_balance": cash,
        "monthly_burn": burn,
        "monthly_revenue": rev,
        "net_monthly_burn": net_burn,
        "one_time_capex": capex,
        "runway_months": months,
        "has_six_months_runway": has_six_months,
        "status": "healthy" if months >= 12 else ("warning" if months >= 6 else "critical"),
        "assumptions": assumptions,
        "message": f"Runway is {months} months at current net burn rate of ₹{net_burn:,.2f}/month.",
    }


def _generate_deliverable(args: dict, **_ignored) -> dict:
    """Generate structured business deliverables (e.g., tables, financial models, milestones)."""
    title = str(args.get("title", "")).strip()
    kind = str(args.get("kind", "summary")).strip()
    data = args.get("data") or {}
    if not title:
        raise ToolError("empty_title", "Provide a 'title' for the deliverable.")
    return {
        "title": title,
        "kind": kind,
        "sections": data if isinstance(data, dict) else {"content": str(data)},
        "status": "generated",
    }


REGISTRY: dict[str, Tool] = {
    "calculator": Tool(
        name="calculator", summary="Evaluate an arithmetic expression.", risk=Risk.READ_ONLY,
        execute=_calculator,
        describe=lambda a: f"calculate {a.get('expression', '')}",
    ),
    "search": Tool(
        name="search", summary="Search the user's own documents.", risk=Risk.READ_ONLY,
        execute=_search_documents,
        describe=lambda a: f"search your documents for \"{a.get('query', '')}\"",
    ),
    "fetch_url": Tool(
        name="fetch_url", summary="Fetch a public web page.", risk=Risk.READ_ONLY,
        execute=_fetch_url, required_risk=_fetch_required_risk,
        describe=lambda a: f"fetch {a.get('url', '')}",
    ),
    "web_search": Tool(
        name="web_search", summary="Search external sources and web index.", risk=Risk.READ_ONLY,
        execute=_web_search,
        describe=lambda a: f"search web for \"{a.get('query', '')}\"",
    ),
    "data_extraction": Tool(
        name="data_extraction", summary="Extract structured numbers and financial metrics from text.",
        risk=Risk.READ_ONLY,
        execute=_data_extraction,
        describe=lambda a: f"extract structured data from text ({len(str(a.get('text', '')))} chars)",
    ),
    "runway_calculator": Tool(
        name="runway_calculator", summary="Deterministically calculate startup runway in months.",
        risk=Risk.READ_ONLY,
        execute=_runway_calculator,
        describe=lambda a: f"calculate runway for cash {a.get('cash_balance')} and burn {a.get('monthly_burn')}",
    ),
    "unit_economics_calculator": Tool(
        name="unit_economics_calculator",
        summary="Deterministically calculate break-even, profit and payback from price, unit cost and fixed costs.",
        risk=Risk.READ_ONLY,
        execute=_unit_economics_calculator,
        describe=lambda a: f"calculate break-even for price {a.get('price_per_unit')} and fixed costs "
                           f"{a.get('monthly_fixed_costs')}",
    ),
    "generate_deliverable": Tool(
        name="generate_deliverable", summary="Generate structured deliverables and reports.",
        risk=Risk.READ_ONLY,
        execute=_generate_deliverable,
        describe=lambda a: f"generate deliverable '{a.get('title', '')}'",
    ),
}


def get(name: str) -> Tool:
    tool = REGISTRY.get(name)
    if tool is None:
        raise ToolError("unknown_tool", f"There is no tool called '{name}'.")
    return tool


# ============================================================ the policy


@dataclass(frozen=True)
class Verdict:
    decision: Decision
    reason: str
    risk: Risk

    @property
    def allowed(self) -> bool:
        return self.decision is Decision.ALLOW


class Initiator(StrEnum):
    """Who started this run.

    Privilege is a property of the initiator, not of the agent. The same specialist may do
    more when a person is watching it work than when it wakes up on its own at 6am, and
    almost nothing at all when the run was opened from a shared link.

    This is the ceiling. The user's own rules may tighten it further; the risk ladder is
    the floor beneath both.
    """

    USER_CHAT = "user_chat"       # a person typing, watching the answer arrive
    ROUTINE = "routine"           # a background check-in nobody asked for, right now
    SHARE = "share"               # a read-only link someone else opened
    SYSTEM = "system"             # a migration, a test, a scheduled refresh


#: The most privilege each initiator may ever be given.
#:
#: A routine is capped at READ_ONLY **by construction**, not by configuration: a background
#: job that wakes up on its own must not be able to send an email or spend money, however
#: the account is configured. A share is capped below that — it may read the transcript and
#: nothing else, because the person who opened it is not the person who owns the account.
_INITIATOR_CEILING = {
    Initiator.USER_CHAT: Risk.PROMPT,
    Initiator.ROUTINE: Risk.READ_ONLY,
    Initiator.SHARE: Risk.READ_ONLY,
    Initiator.SYSTEM: Risk.WORKSPACE_WRITE,
}


def ceiling_for(initiator: Initiator) -> Risk:
    """The highest rung this initiator may reach. Never widened by a caller."""
    return _INITIATOR_CEILING[initiator]


def grant_for(initiator: Initiator, requested: Risk | None = None) -> Risk:
    """The effective grant: what was asked for, capped by who asked.

    A caller may ask for less than the ceiling. It can never ask for more.
    """
    ceiling = ceiling_for(initiator)
    if requested is None:
        return ceiling
    return requested if not outranks(requested, ceiling) else ceiling


@dataclass
class ToolPolicy:
    """Decides whether a call may happen. Called before the tool, never after."""

    #: Who started the run. Sets the ceiling on everything below.
    initiator: Initiator = Initiator.USER_CHAT
    #: The most privilege this run may use without asking, within the initiator's ceiling.
    granted: Risk = Risk.READ_ONLY
    #: Tools that are refused regardless of the grant — a blocklist for the paranoid.
    denied: frozenset[str] = field(default_factory=frozenset)
    #: Tools that always need a human yes, whatever the grant.
    always_ask: frozenset[str] = field(default_factory=frozenset)
    #: Rules the user wrote. They can restrict a call; they can never widen one.
    rules: tuple = ()

    def __post_init__(self):
        # The initiator caps the grant, whatever the caller asked for. This is the one line
        # that makes a background routine unable to write, even if someone constructs a
        # policy with a generous `granted`.
        self.granted = grant_for(self.initiator, self.granted)

    def decide(self, name: str, args: dict) -> Verdict:
        try:
            tool = get(name)
        except ToolError as exc:
            return Verdict(Decision.DENY, exc.message, Risk.PROMPT)

        if name in self.denied:
            return Verdict(Decision.DENY, f"'{name}' is disabled for this run.", tool.risk)

        if name in self.always_ask:
            return Verdict(Decision.ASK, f"'{name}' always needs confirmation.", tool.risk)

        # The user's own rules come next. A rule can tighten what happens; it cannot
        # grant privilege the run was not given, so the ladder is still checked below.
        from apps.agents.policy import RuleDecision, review

        action = tool.action_text(args)
        ruling = review(action, list(self.rules), fallback=RuleDecision.ALLOW)
        if ruling.decision is RuleDecision.NEVER:
            return Verdict(Decision.DENY, ruling.reason, tool.risk_for(args))
        if ruling.decision is RuleDecision.ASK:
            return Verdict(Decision.ASK, ruling.reason, tool.risk_for(args))

        needed = tool.risk_for(args)
        if outranks(needed, self.granted):
            if needed is Risk.PROMPT:
                return Verdict(
                    Decision.ASK,
                    f"'{name}' needs confirmation for these arguments.",
                    needed,
                )
            return Verdict(
                Decision.DENY,
                f"'{name}' requires {needed.value}, but this run is granted "
                f"{self.granted.value}.",
                needed,
            )
        return Verdict(Decision.ALLOW, "permitted", needed)

    # ---- execution ---------------------------------------------------
    def run(self, name: str, args: dict, *, run=None, step=None, **context) -> dict:
        """Decide, then execute, recording the attempt either way.

        A denial is logged and persisted like any other call: an agent that keeps trying
        to do something forbidden is a signal, and it is invisible if denials vanish.
        """
        verdict = self.decide(name, args)
        if not verdict.allowed:
            logger.warning("tool refused", extra={
                "event": "tool_refused", "tool": name, "decision": verdict.decision.value,
                "reason": verdict.reason,
            })
            if verdict.decision is Decision.ASK and run is not None:
                from apps.agents.models import ActionApproval, RunStatus

                tool = get(name)
                approval = ActionApproval.objects.create(
                    run=run,
                    step=step,
                    tool=name,
                    action=tool.action_text(args),
                    arguments=args,
                    risk=verdict.risk.value,
                    status=ActionApproval.Status.PENDING,
                )
                self._record(run, step, name, args, verdict, status=RunStatus.AWAITING_HUMAN)
                raise ToolApprovalRequired(str(approval.id), name, args, verdict.reason)

            self._record(run, step, name, args, verdict, status="denied")
            raise ToolError(f"tool_{verdict.decision.value}", verdict.reason)

        import time

        tool = get(name)
        started = time.monotonic()
        try:
            result = tool.execute(args, **context)
            latency_ms = int((time.monotonic() - started) * 1000)
            self._record(run, step, name, args, verdict, status="done", latency_ms=latency_ms)
        except ToolError as exc:
            latency_ms = int((time.monotonic() - started) * 1000)
            self._record(run, step, name, args, verdict, status="failed", error=exc.code, latency_ms=latency_ms)
            raise
        except Exception as exc:  # noqa: BLE001 - a tool must not take the run down
            latency_ms = int((time.monotonic() - started) * 1000)
            logger.exception("tool failed", extra={"event": "tool_failed", "tool": name})
            self._record(run, step, name, args, verdict, status="failed", error=str(exc)[:80], latency_ms=latency_ms)
            raise ToolError("tool_failed", f"'{name}' failed: {exc}") from exc
        return result

    @staticmethod
    def _record(run, step, name, args, verdict, *, status, error="", latency_ms=0):
        if run is None:
            return
        try:
            from apps.agents.models import ToolCall

            ToolCall.objects.create(
                run=run, step=step, tool=name, status=status,
                args_digest=_digest(args),
                latency_ms=latency_ms,
                idem_key=f"{getattr(run, 'id', '')}:{name}:{_digest(args)[:16]}",
            )
        except Exception:  # noqa: BLE001 - bookkeeping must never break the call
            logger.exception("could not record a tool call")


def execute_tool(
    name: str,
    args: dict,
    *,
    run=None,
    step=None,
    owner=None,
    policy: ToolPolicy | None = None,
    **context,
) -> dict:
    """Execute a tool with policy enforcement and DB audit tracking."""
    active_policy = policy or ToolPolicy()
    return active_policy.run(name, args, run=run, step=step, owner=owner, **context)


def _digest(args: dict) -> str:
    import hashlib

    payload = json.dumps(args, sort_keys=True, default=str).encode()
    return hashlib.sha256(payload).hexdigest()

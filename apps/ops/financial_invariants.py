"""SALAAR Financial Invariants & Integrity Validation Engine (Phase 06.3.7.4).

Architectural Mandate:
SALAAR must validate what the founder actually receives, not merely what its
internal engine intended to generate.

Deterministic validation of:
1. Exact integer budget closure in INR.
2. Scoped budget allocation parsing (tables and colon/bullet lists).
3. Adversarial financial input handling (negative outlays, zero allocations, ranges, decimals).
4. Multi-dimensional working capital runway (fixed overhead vs total operating burn).
5. Deterministic month-by-month cash flow waterfall simulation.
6. Reconciliation between authoritative internal plan, validator input, and final response.
7. Narrative-to-table consistency and multi-table reconciliation.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation
from enum import Enum
from typing import Any


class InvariantSeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


@dataclass
class InvariantViolation:
    rule_id: str
    severity: InvariantSeverity
    description: str
    claimed_value: str
    calculated_value: str
    context: str = ""


@dataclass
class FinancialValidationReport:
    is_valid: bool
    violations: list[InvariantViolation] = field(default_factory=list)
    reconciled_budget_total: float | None = None
    calculated_runway_months: float | None = None
    calculated_breakeven_units: int | None = None
    execution_id: str | None = None
    metrics_found: dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return not any(v.severity == InvariantSeverity.ERROR for v in self.violations)

    @property
    def has_critical_errors(self) -> bool:
        return any(v.severity == InvariantSeverity.ERROR for v in self.violations)


def to_inr_int(val: Any) -> int:
    """Canonical Decimal-based half-up rounding for INR monetary amounts.

    Eliminates IEEE-754 binary floating-point drift and Python banker's rounding.
    Conforms strictly to Indian accounting practices:
      0.01 -> 0
      0.49 -> 0
      0.50 -> 1
      0.99 -> 1
      1.50 -> 2
      -0.50 -> -1
      -1.50 -> -2
    """
    if val is None:
        return 0
    if isinstance(val, int):
        return val
    try:
        if isinstance(val, float):
            val_str = f"{val:.6f}".rstrip("0").rstrip(".")
        else:
            val_str = re.sub(r"[₹`*]|rs\.?|inr", "", str(val).strip(), flags=re.I).replace(",", "").strip()
        if not val_str or val_str == "-":
            return 0
        d = Decimal(val_str)
        return int(d.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError, TypeError):
        try:
            return int(round(float(val)))
        except (ValueError, TypeError):
            return 0


def parse_inr_amount(val_str: str, unit_str: str = "") -> float:
    """Robust conversion of Indian currency strings (lakhs, crores, k, raw, ranges, negatives) to float."""
    if not val_str:
        return 0.0
    orig_text = f"{val_str} {unit_str}".strip()
    text = orig_text.lower()

    # Detect negative signs before stripping currency symbols (excluding range expressions)
    is_range = bool(re.search(r"\d+(?:,\d+)*(?:\.\d+)?\s*(?:k|lakh|cr)?\s*[–-]\s*(?:₹|rs\.?|inr)?\s*\d+", orig_text, re.I))
    is_negative = False if is_range else bool(re.search(r"(?:^\s*-\s*(?:₹|rs\.?|inr)?|^\s*(?:₹|rs\.?|inr)\s*-\s*|\(\s*-\s*(?:₹|rs\.?|inr)?|[\s:]-\s*(?:₹|rs\.?|inr)\s*)[\d.]+", orig_text, re.I))
    text = re.sub(r"[₹`*]|rs\.?|inr", "", text).strip()

    # Handle range expressions like "1.7–2.1 lakh" or "1.7-2.1" by extracting upper bound
    range_match = re.search(r"(\d+(?:,\d+)*(?:\.\d+)?)\s*(?:k|lakh|lacs|lac|cr|crore)?\s*[–-]\s*(\d+(?:,\d+)*(?:\.\d+)?)", text)
    multiplier = 1.0
    # DEF-010b: a unit counts only as a whole word (it may follow a digit: "1.5cr", "5lakh").
    # A substring test multiplied "in-cr-ease", "des-cr-iption", "a-cr-oss" by a crore and
    # "p-lac-e", "b-lac-k" by a lakh, turning "₹5,03,000 to increase orders" into ₹5 lakh crore.
    if re.search(r"(?<![a-z])(?:crores?|cr)\b", text):
        multiplier = 10_000_000.0
    elif re.search(r"(?<![a-z])(?:lakhs?|lacs?)\b", text) or re.search(r"(?:[0-9.]+\s*[lL]\b|\b[lL]\b)", text):
        multiplier = 100_000.0
    elif re.search(r"(?:\bk\b|\d\s*k\b|thousand)", text):
        multiplier = 1_000.0

    if range_match:
        try:
            high = float(range_match.group(2).replace(",", ""))
            res = high * multiplier
            return -res if is_negative else res
        except ValueError:
            pass

    # Extract first valid numeric string
    num_match = re.search(r"(\d+(?:,\d+)*(?:\.\d+)?)", text)
    if not num_match:
        return 0.0

    try:
        raw_val = float(num_match.group(1).replace(",", ""))
        res = raw_val * multiplier
        return -res if is_negative else res
    except ValueError:
        return 0.0


@dataclass
class MonthlyCashFlowStep:
    month: int
    opening_cash: float
    sales_collections: float
    setup_capex: float
    inventory_purchases: float
    fixed_overhead: float
    variable_expenses: float
    contingency: float
    total_outflows: float
    net_cash_flow: float
    closing_cash: float


@dataclass
class CashFlowWaterfall:
    initial_capital: float
    setup_investment: float
    working_capital_reserve: float
    monthly_fixed_overhead: float
    steps: list[MonthlyCashFlowStep] = field(default_factory=list)
    min_cash_balance: float = 0.0
    is_solvent: bool = True
    depletion_month: int | None = None
    calculated_fixed_runway_months: float = 0.0
    calculated_total_runway_months: float = 0.0


def build_monthly_cash_flow_projection(
    initial_capital: float,
    setup_investment: float,
    working_capital_reserve: float,
    monthly_fixed_overhead: float,
    monthly_variable_expenses: float,
    monthly_collections: list[float],
    contingency_rate: float = 0.05,
) -> CashFlowWaterfall:
    """Build month-by-month deterministic cash flow waterfall verifying liquidity and runway."""
    steps: list[MonthlyCashFlowStep] = []
    current_cash = working_capital_reserve
    min_cash = current_cash
    depletion_month = None

    for m_idx, collections in enumerate(monthly_collections, 1):
        opening = current_cash
        capex = 0.0
        inventory = monthly_variable_expenses * 0.5
        fixed = monthly_fixed_overhead
        variable = monthly_variable_expenses * 0.5
        contingency = (fixed + variable + inventory) * contingency_rate
        outflows = capex + inventory + fixed + variable + contingency
        net = collections - outflows
        closing = opening + net

        if closing < min_cash:
            min_cash = closing
        if closing < 0 and depletion_month is None:
            depletion_month = m_idx

        steps.append(MonthlyCashFlowStep(
            month=m_idx,
            opening_cash=round(opening, 2),
            sales_collections=round(collections, 2),
            setup_capex=round(capex, 2),
            inventory_purchases=round(inventory, 2),
            fixed_overhead=round(fixed, 2),
            variable_expenses=round(variable, 2),
            contingency=round(contingency, 2),
            total_outflows=round(outflows, 2),
            net_cash_flow=round(net, 2),
            closing_cash=round(closing, 2),
        ))
        current_cash = closing

    fixed_runway = round(working_capital_reserve / monthly_fixed_overhead, 2) if monthly_fixed_overhead > 0 else 0.0
    total_monthly_burn = monthly_fixed_overhead + monthly_variable_expenses
    total_runway = round(working_capital_reserve / total_monthly_burn, 2) if total_monthly_burn > 0 else 0.0

    return CashFlowWaterfall(
        initial_capital=initial_capital,
        setup_investment=setup_investment,
        working_capital_reserve=working_capital_reserve,
        monthly_fixed_overhead=monthly_fixed_overhead,
        steps=steps,
        min_cash_balance=round(min_cash, 2),
        is_solvent=(depletion_month is None),
        depletion_month=depletion_month,
        calculated_fixed_runway_months=fixed_runway,
        calculated_total_runway_months=total_runway,
    )


def extract_runway_and_burn_metrics(text: str) -> dict[str, Any]:
    """Parse working capital reserves, claimed runway months, and monthly burn (fixed vs total) from text."""
    wc_val: float | None = None
    claimed_months: float | None = None

    # 1. Search for Working Capital reserve block / section
    for m in re.finditer(
        r"(?i)(?:^|[\r\n])(?:#*\s*)?(?:working\s*capital|cash\s*reserve|buffer\s*reserve|dedicated\s*reserve|contingency\s*reserve)[:\s\n]+([^#\n]+(?:\n[^#\n]+)?)",
        text,
    ):
        block = m.group(0)
        amt_m = re.search(r"(?i)(?:₹|rs\.?|inr)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(lakh|lakhs|l|k|crore)?", block)
        if amt_m:
            amt = parse_inr_amount(amt_m.group(1), amt_m.group(2) or "")
            mon_m = re.search(r"(?i)(?:first\s*|covers?\s*|for\s*|guaranteed\s*)?\b(\d+(?:\.\d+)?)\b\s*months?", block)
            if mon_m:
                try:
                    mon = float(mon_m.group(1))
                    if mon > 0:
                        claimed_months = mon
                except ValueError:
                    pass
            if amt >= 500:
                wc_val = amt
                break

    # Also search overall text for claimed runway months if not found in section
    if claimed_months is None:
        mon_m2 = re.search(
            r"(?i)(?:covers?|runway\s*(?:of|is)?|for\s*(?:the\s*)?first|guaranteed)\s*\b(\d+(?:\.\d+)?)\b\s*months?(?!\s*(?:advance|deposit|lease))",
            text,
        )
        if mon_m2:
            try:
                claimed_months = float(mon_m2.group(1))
            except ValueError:
                pass
        else:
            mon_m3 = re.search(
                r"(?i)\b(\d+(?:\.\d+)?)\b\s*months?\s*(?:of\s*)?(?:operational\s*runway|runway|coverage|fixed\s*burn\s*coverage)",
                text,
            )
            if mon_m3:
                try:
                    claimed_months = float(mon_m3.group(1))
                except ValueError:
                    pass

    # 2. Parse Stated Monthly Fixed Operating Burn & Total Monthly Burn
    burn_min, burn_max = None, None
    stated_fixed_burn: float | None = None

    fixed_burn_m = re.search(
        r"(?i)(?:total\s*monthly\s*fixed\s*(?:operating\s*)?burn|monthly\s*fixed\s*(?:operating\s*)?burn|monthly\s*fixed\s*burn|fixed\s*monthly\s*burn)[\s|:*`₹rs\.inr]*([0-9.,]+)(?:\s*[–-]\s*(?:inr|rs\.?|₹)?\s*([0-9.,]+))?\s*(lakh|lakhs|l|k|crore)?",
        text,
    )
    if fixed_burn_m:
        unit = fixed_burn_m.group(3) or ""
        stated_fixed_burn = parse_inr_amount(fixed_burn_m.group(1), unit)

    burn_m = re.search(
        r"(?i)(?:total\s*monthly\s*operating\s*burn|total\s*monthly\s*burn|total\s*monthly\s*expenses|(?<!fixed\s)monthly\s*burn)[\s|:*`₹rs\.inr]*([0-9.,]+)(?:\s*[–-]\s*(?:inr|rs\.?|₹)?\s*([0-9.,]+))?\s*(lakh|lakhs|l|k|crore)?",
        text,
    )
    if burn_m:
        unit = burn_m.group(3) or ""
        burn_min = parse_inr_amount(burn_m.group(1), unit)
        burn_max = parse_inr_amount(burn_m.group(2), unit) if burn_m.group(2) else burn_min

    # 3. Parse Fixed Overhead line items if no single summary figure
    if stated_fixed_burn is not None:
        fixed_min = stated_fixed_burn
        fixed_max = stated_fixed_burn
        has_fixed = True
    else:
        fixed_min = 0.0
        fixed_max = 0.0
        has_fixed = False

        rent_m = re.search(r"(?i)\brent\b[\s|:₹rs\.inr]*([0-9.,]+)(?:\s*[–-]\s*(?:inr|rs\.?|₹)?\s*([0-9.,]+))?\s*(lakh|lakhs|l|k)?", text)
        if rent_m:
            u = rent_m.group(3) or ""
            r_min = parse_inr_amount(rent_m.group(1), u)
            r_max = parse_inr_amount(rent_m.group(2), u) if rent_m.group(2) else r_min
            if r_min >= 1000:
                fixed_min += r_min
                fixed_max += r_max
                has_fixed = True

        staff_m = re.search(r"(?i)(?:staff|salaries|salary|wages|helper)[\s|:₹rs\.inr]*([0-9.,]+)(?:\s*[–-]\s*(?:inr|rs\.?|₹)?\s*([0-9.,]+))?\s*(lakh|lakhs|l|k)?", text)
        if staff_m:
            u = staff_m.group(3) or ""
            s_min = parse_inr_amount(staff_m.group(1), u)
            s_max = parse_inr_amount(staff_m.group(2), u) if staff_m.group(2) else s_min
            if s_min >= 1000:
                fixed_min += s_min
                fixed_max += s_max
                has_fixed = True

    return {
        "working_capital": wc_val,
        "claimed_months": claimed_months,
        "total_burn_min": burn_min,
        "total_burn_max": burn_max,
        "fixed_burn_min": fixed_min if has_fixed else None,
        "fixed_burn_max": fixed_max if has_fixed else None,
    }


#: A heading line: markdown "#".."######", or a line that is ONLY bold text (optionally ending
#: with a colon), e.g. "**Monthly Cash Flow**". A bullet such as "*   **Rent:** ₹45,000" or a
#: label line such as "**Total:** ₹5,00,000" is not a heading.
_MD_HEADING = re.compile(r"^#{1,6}\s+\S")
_BOLD_HEADING = re.compile(r"^(?:\*\*|__)(?![*_\s]).*?(?:\*\*|__):?$")


def _is_heading_line(stripped: str) -> bool:
    return bool(_MD_HEADING.match(stripped) or _BOLD_HEADING.match(stripped))


def _heading_text(stripped: str) -> str:
    text = re.sub(r"^#{1,6}\s*", "", stripped)
    text = re.sub(r"^(?:\*\*|__)|(?:\*\*|__):?$", "", text)
    return text.strip()


def find_budget_section(text: str) -> str | None:
    """The startup budget/setup allocation section, or None when there is none.

    DEF-010c: the section ends at the NEXT heading, whatever it says, and a missing section is
    reported as missing - never replaced by the whole answer, which always over-counts because
    it also holds revenue, burn, reserves and monthly totals.
    """
    lines = text.split("\n")
    in_section = False
    section_lines: list[str] = []

    start_patterns = [
        r"(?i)^#*\s*(?:setup\s*costs?|startup\s*budget|capital\s*allocation|initial\s*investment|setup\s*costs?\s*&\s*working\s*capital)",
        r"(?i)^[A-Z0-9\s-]*setup\s*costs?\b",
    ]
    end_patterns = [
        r"(?i)^#*\s*(?:monthly\s*operating|monthly\s*expenses|monthly\s*burn|recurring\s*burn|operating\s*burn|90[\s-]?day\s*plan|break[\s-]?even|regulatory|key\s*risks|do\s*this\s*next)",
        r"(?i)^[A-Z0-9\s-]*monthly\s*operating\s*expenses\b",
        r"(?i)^[A-Z0-9\s-]*90[\s-]?day\s*(?:plan|execution)\b",
    ]

    for line in lines:
        stripped = line.strip()
        if not in_section:
            # A heading is matched on its words, so "**Startup Budget**" and "## Startup Budget"
            # start a section exactly as a plain "Startup budget" line does.
            candidate = _heading_text(stripped) if _is_heading_line(stripped) else stripped
            if any(re.search(p, candidate) for p in start_patterns):
                in_section = True
                section_lines.append(line)
        else:
            if _is_heading_line(stripped) or any(re.search(ep, stripped) for ep in end_patterns):
                break
            section_lines.append(line)

    return "\n".join(section_lines) if section_lines else None


def extract_budget_section(text: str) -> str:
    """Backward-compatible wrapper: the budget section, or the whole text when there is none.

    Allocation parsing must use `find_budget_section` and treat None as "no budget found".
    """
    section = find_budget_section(text)
    return section if section is not None else text


#: DEF-CC-059 T1 (SIGN-47): a label on the fence line before the JSON ("```table Setup budget {...}"), read exactly as the
#: page's DESCRIBED_FENCE reads it (frontend/assets/markdown.js): label = the rest of the fence line up to the first "{".
#: Such a block with a valid JSON object is drawn by the page, so it is never "malformed" (rule 12, lifts only). Its rows
#: are read only when `read_labelled` (a plan answer, the one place where "malformed" was an ERROR); otherwise it is
#: skipped, so the lines read are exactly those read before.
_FENCE_LABEL = re.compile(r"([^\n{`]*)(\{[\s\S]*)$")


#: DEF-CC-059 T2 (SIGN-47, narrowed under SIGN-49; rule 12, lifts only): a broken ```table block still counts as a
#: malformed budget table when it names a budget (the header words the reader already uses for pipe tables below) OR
#: carries a rupee figure. Only a broken table with neither - a competitor list, a timeline, a GST scheme comparison in
#: percentages - stops holding a plan back. Narrowed because the answer check does not read figures inside a broken
#: table, and the page offers its data under "Show the data": a broken money table must not slip through unchecked.
#: Only removes "malformed" flags: a broken block never adds a line item.
_BUDGET_WORDS = ("budget", "allocation", "capital outlay", "capital expenditure", "setup cost", "capital commitment",
                 "initial capital", "startup capital")
_RUPEES = re.compile(r"(?i)₹|\brs\.?\s*\d|\binr\b|\d\s*(?:lakhs?|lacs?|crores?)\b")


def _names_budget(block_text: str) -> bool:
    lowered = (block_text or "").lower()
    return any(word in lowered for word in _BUDGET_WORDS) or bool(_RUPEES.search(block_text or ""))


def parse_budget_allocations(text: str, return_metadata: bool = False, read_labelled: bool = False) -> tuple[Any, ...]:
    """Extract line items (name, amount, percentage), stated total, and structural anomaly metadata.
    
    Scoped strictly to the startup budget section to avoid conflating monthly OpEx or projections.
    """
    items: list[tuple[str, float, float | None]] = []
    stated_total: float | None = None
    metadata: dict[str, Any] = {
        "all_table_totals": [],
        "malformed_json": False,
        "truncated_table": False,
        "has_range_items": [],
        "multiple_tables": False,
    }

    # DEF-010c: free-text lines ("Label: ₹N") are read as allocations ONLY inside a found budget
    # section. Self-identifying structures (a ```table block, or a pipe table whose header names a
    # budget/allocation) are still read anywhere, so a plan keeps failing closed on its own table.
    budget_section = find_budget_section(text)
    metadata["budget_section_found"] = budget_section is not None
    scoped_text = budget_section if budget_section is not None else text

    # 1. Check for JSON visual table blocks (```table { ... } ```)
    raw_json_blocks = list(re.finditer(r"```table\s*(.*?)\s*```", text, re.DOTALL))
    for m in raw_json_blocks:
        block_text = m.group(1).strip()
        labelled = _FENCE_LABEL.match(block_text) if not block_text.startswith("{") else None
        if labelled:
            try:
                labelled_data = json.loads(labelled.group(2))
            except ValueError:
                labelled_data = None
            if isinstance(labelled_data, dict):
                if not read_labelled:
                    continue            # drawn by the page; outside a plan its rows are not read, as before
                block_text = labelled.group(2)
        try:
            data = json.loads(block_text)
            header_str = (data.get("title", "") + " " + " ".join(data.get("columns", []))).lower()
            if any(h in header_str for h in ("monthly", "opex", "burn", "waterfall", "cash flow")):
                continue
            rows = data.get("rows", [])
            for r in rows:
                if len(r) >= 2:
                    name = str(r[0]).strip()
                    amt_str = str(r[1]).strip()
                    pct_str = str(r[2]).strip() if len(r) > 2 else ""
                    is_total = bool(re.search(r"\b(total|sum|grand\s*total)\b", name, re.I))
                    amt = parse_inr_amount(amt_str)
                    pct = None
                    m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%", pct_str)
                    if m_pct:
                        try:
                            pct = float(m_pct.group(1))
                        except ValueError:
                            pass
                    
                    if is_total:
                        stated_total = amt
                        metadata["all_table_totals"].append(amt)
                    else:
                        items.append((name, amt, pct))
            if items:
                return (items, stated_total, metadata) if return_metadata else (items, stated_total)
        except Exception:
            if _names_budget(block_text):          # DEF-CC-059 T2
                metadata["malformed_json"] = True

    lines = scoped_text.strip().split("\n")

    # 2. Group lines into distinct table blocks
    tables: list[list[str]] = []
    curr_table: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            curr_table.append(stripped)
        else:
            if curr_table:
                tables.append(curr_table)
                curr_table = []
    if curr_table:
        tables.append(curr_table)

    # 3. Check for truncated markdown table (e.g. pipe header with no body rows or broken syntax)
    for table_rows in tables:
        if len(table_rows) < 3 and any("category" in r.lower() or "budget" in r.lower() for r in table_rows):
            metadata["truncated_table"] = True

    # 4. Search for the startup budget allocation table blocks
    found_tables_count = 0
    for table_rows in tables:
        if len(table_rows) < 3:
            continue
        header = table_rows[0].lower()
        if any(h in header for h in ("monthly", "opex", "operating expense", "burn", "recurring", "competitor", "rival", "player", "feature", "milestone", "roadmap", "channel", "campaign", "pricing band")):
            continue

        if any(h in header for h in ("startup budget", "budget allocation", "capital outlay", "capital expenditure", "setup cost", "capital commitment", "initial capital", "startup capital", "budget (", "allocation (", "budget", "allocation")):
            found_tables_count += 1
            table_items: list[tuple[str, float, float | None]] = []
            table_stated_total: float | None = None

            for row in table_rows[2:]:
                cols = [c.strip() for c in row.split("|")[1:-1]]
                if len(cols) < 2:
                    continue

                first_col = cols[0].lower()
                is_total_row = bool(re.search(r"\b(total|sum|grand\s*total)\b", first_col))

                amt: float | None = None
                pct: float | None = None

                # Check if amount cell specifically contains range expression (e.g. ₹30,000–₹40,000 or 1.7-2.1L)
                for col_idx, col in enumerate(cols):
                    if col_idx > 0 and not is_total_row:
                        if re.search(r"(?:₹|rs\.?|inr)?\s*\d+(?:,\d+)*(?:\.\d+)?\s*[–-]\s*(?:₹|rs\.?|inr)?\s*\d+(?:,\d+)*(?:\.\d+)?\s*(?:lakh|lakhs|l|k|crore)?", col, re.I):
                            if cols[0] not in metadata["has_range_items"]:
                                metadata["has_range_items"].append(cols[0])

                for col_idx, col in enumerate(cols):
                    m_pct = re.search(r"(\d+(?:\.\d+)?)\s*%", col)
                    if m_pct and pct is None and col_idx > 0:
                        try:
                            pct = float(m_pct.group(1))
                        except ValueError:
                            pass

                    # Detect zero or negative or regular amount
                    # Check negative: -₹10,000 or -50000
                    has_neg = bool(re.search(r"(?:^|[\s:])-\s*(?:₹|rs\.?|inr)?\s*[\d.]+|(?:\(\s*-\s*(?:₹|rs\.?|inr)?\s*[\d.,]+\s*\))", col, re.I))
                    # Check explicit zero: ₹0 or 0.00
                    has_zero = bool(re.search(r"(?:₹|rs\.?|inr)?\s*0(?:\.00?)?\b", col, re.I)) and not re.search(r"[1-9]", col)

                    m_amt = re.search(r"(?:₹|rs\.?|inr)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(lakh|lakhs|l|k|crore)?", col, re.I)
                    if (m_amt or has_zero or has_neg) and amt is None and col_idx > 0:
                        val = parse_inr_amount(col)
                        if has_neg and val > 0:
                            val = -val
                        if has_zero:
                            val = 0.0
                        amt = val

                if is_total_row:
                    if amt is not None:
                        table_stated_total = amt
                        metadata["all_table_totals"].append(amt)
                elif amt is not None:
                    item_name = re.sub(r"[*_`]", "", cols[0]).strip()
                    table_items.append((item_name, amt, pct))

            if table_items:
                if not items:
                    items = table_items
                    stated_total = table_stated_total
                elif table_stated_total is not None and stated_total is not None:
                    if abs(table_stated_total - stated_total) >= 1.0:
                        metadata["multiple_tables"] = True

    if items:
        return (items, stated_total, metadata) if return_metadata else (items, stated_total)

    # DEF-010c: no budget section and no budget table means NO allocations. Reading "Label: ₹N"
    # lines from the whole answer turned month, burn and reserve figures into line items and
    # blocked a correct ₹5,00,000 budget as ₹9,11,000.
    if budget_section is None:
        return (items, stated_total, metadata) if return_metadata else (items, stated_total)

    # 5. If no table items found, parse colon/bullet lists within scoped budget section
    for line in lines:
        line_clean = line.strip().lstrip("-*• ")
        if ":" in line_clean:
            parts = line_clean.split(":", 1)
            cat = parts[0].strip()
            rest = parts[1].strip()

            cat_lower = cat.lower()
            # Skip multi-sentence or narrative sentences masquerading as line items
            if len(cat) > 60 or cat.count(".") > 0:
                continue
            if any(cat_lower.startswith(prefix) for prefix in (
                "note", "summary", "conclusion", "objective", "verdict", "the bottom line", "bottom line", "your money split", "headline",
                "context", "reality check", "do this next", "guidance", "next action", "action"
            )):
                continue

            is_total = bool(re.search(r"\b(total|sum|grand\s*total)\b", cat_lower))
            has_neg = bool(re.search(r"(?:^|[\s:])-\s*(?:₹|rs\.?|inr)?\s*\d+|(?:\(\s*-\s*(?:₹|rs\.?|inr)?\s*\d+)", rest, re.I))
            has_zero = bool(re.search(r"(?:₹|rs\.?|inr)\s*0(?:\.00?)?\b|\b0(?:\.00?)?\s*(?:₹|rs\.?|inr)\b", rest, re.I))
            amt_m = re.search(r"(?:₹|rs\.?|inr)\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(lakh|lakhs|l|k|crore)?|(\d+(?:,\d+)*(?:\.\d+)?)\s*(lakh|lakhs|l|k|crore)", rest, re.I)
            pct_m = re.search(r"(\d+(?:\.\d+)?)\s*%", rest)
            pct = float(pct_m.group(1)) if pct_m else None

            if amt_m or has_zero or has_neg:
                val = parse_inr_amount(rest)
                if has_neg and val > 0:
                    val = -val
                if has_zero:
                    val = 0.0

                if is_total:
                    stated_total = val
                    metadata["all_table_totals"].append(val)
                else:
                    item_name = re.sub(r"[*_`]", "", cat).strip()
                    items.append((item_name, val, pct))

    # Also detect standalone "Total: ₹X" at the end of section
    if stated_total is None:
        tot_m = re.search(r"(?i)\b(?:total|grand\s*total)\s*[:=]\s*(?:₹|rs\.?|inr)?\s*(\d+(?:,\d+)*(?:\.\d+)?)\s*(lakh|lakhs|l|k|crore)?", scoped_text)
        if tot_m:
            stated_total = parse_inr_amount(tot_m.group(1), tot_m.group(2) or "")
            metadata["all_table_totals"].append(stated_total)

    return (items, stated_total, metadata) if return_metadata else (items, stated_total)


class FinancialInvariantValidator:
    """Deterministic validation of financial models, blueprints and delivered final responses."""

    @staticmethod
    def validate_daily_to_monthly_revenue(
        daily_units: float,
        price_per_unit: float,
        stated_monthly_revenue: float,
        operating_days_per_month: int = 30,
        tolerance_pct: float = 5.0,
    ) -> list[InvariantViolation]:
        """Verify that daily ticket volume multiplied by price reconciles with stated monthly revenue."""
        violations = []
        expected_monthly = daily_units * price_per_unit * operating_days_per_month
        diff = abs(expected_monthly - stated_monthly_revenue)
        pct_diff = (diff / expected_monthly) * 100 if expected_monthly > 0 else 0.0

        if pct_diff > tolerance_pct:
            violations.append(InvariantViolation(
                rule_id="DAILY_TO_MONTHLY_REVENUE_MISMATCH",
                severity=InvariantSeverity.ERROR,
                description=(
                    f"Stated monthly revenue (₹{stated_monthly_revenue:,.2f}) contradicts derived daily revenue "
                    f"({daily_units} units/day * ₹{price_per_unit:.2f} * {operating_days_per_month} days = ₹{expected_monthly:,.2f})"
                ),
                claimed_value=f"₹{stated_monthly_revenue:,.2f}",
                calculated_value=f"₹{expected_monthly:,.2f}",
            ))
        return violations

    @staticmethod
    def validate_budget_split(
        line_items: list[tuple[str, float]],
        total_budget: float,
        tolerance_pct: float = 0.5,
    ) -> list[InvariantViolation]:
        """Verify that line items sum exactly to total budget."""
        violations = []
        if not line_items:
            return violations

        line_sum_int = sum(to_inr_int(amount) for _, amount in line_items)
        total_budget_int = to_inr_int(total_budget)
        discrepancy = abs(line_sum_int - total_budget_int)
        pct_diff = (discrepancy / total_budget) * 100 if total_budget > 0 else 0.0

        if pct_diff > tolerance_pct:
            violations.append(InvariantViolation(
                rule_id="BUDGET_SUM_RECONCILIATION",
                severity=InvariantSeverity.ERROR,
                description=f"Sum of budget lines (₹{line_sum_int:,}) does not match total allocated budget (₹{total_budget_int:,})",
                claimed_value=f"₹{total_budget_int:,}",
                calculated_value=f"₹{line_sum_int:,}",
            ))
        return violations

    @staticmethod
    def validate_working_capital_runway(
        allocated_working_capital: float,
        monthly_fixed_burn: float,
        claimed_months: float,
    ) -> list[InvariantViolation]:
        """Verify that working capital allocation mathematically supports the claimed runway."""
        violations = []
        if monthly_fixed_burn <= 0:
            return violations

        actual_runway = allocated_working_capital / monthly_fixed_burn
        if actual_runway < (claimed_months * 0.90):
            violations.append(InvariantViolation(
                rule_id="WORKING_CAPITAL_RUNWAY_DEFICIT",
                severity=InvariantSeverity.ERROR,
                description=(
                    f"Allocated working capital (₹{allocated_working_capital:,.2f}) covers only "
                    f"{actual_runway:.2f} months of monthly fixed burn (₹{monthly_fixed_burn:,.2f}), "
                    f"violating claimed runway of {claimed_months:.1f} months."
                ),
                claimed_value=f"{claimed_months:.1f} Months",
                calculated_value=f"{actual_runway:.2f} Months",
            ))
        return violations

    @staticmethod
    def validate_channel_contribution_margin(
        channel_name: str,
        price_per_order: float,
        food_packaging_cost: float,
        aggregator_commission: float,
        claimed_contribution: float,
    ) -> list[InvariantViolation]:
        """Verify channel-specific unit economics invariant."""
        violations = []
        expected_contribution = price_per_order - food_packaging_cost - aggregator_commission
        if abs(expected_contribution - claimed_contribution) > 0.05:
            violations.append(InvariantViolation(
                rule_id="CHANNEL_CONTRIBUTION_MARGIN_MISMATCH",
                severity=InvariantSeverity.ERROR,
                description=(
                    f"Channel '{channel_name}' contribution per order (₹{claimed_contribution:.2f}) "
                    f"contradicts verified formula: ₹{price_per_order:.2f} - ₹{food_packaging_cost:.2f} - "
                    f"₹{aggregator_commission:.2f} = ₹{expected_contribution:.2f}"
                ),
                claimed_value=f"₹{claimed_contribution:.2f}",
                calculated_value=f"₹{expected_contribution:.2f}",
            ))
        return violations

    @staticmethod
    def validate_breakeven_consistency(
        monthly_fixed_costs: float,
        contribution_per_unit: float,
        claimed_breakeven_units: int,
    ) -> list[InvariantViolation]:
        """Verify break-even volume invariant."""
        violations = []
        if contribution_per_unit <= 0:
            violations.append(InvariantViolation(
                rule_id="ZERO_OR_NEGATIVE_CONTRIBUTION",
                severity=InvariantSeverity.ERROR,
                description="Contribution per unit is zero or negative; business cannot break even.",
                claimed_value=f"₹{contribution_per_unit:.2f}",
                calculated_value="Positive contribution required",
            ))
            return violations

        exact_breakeven = math.ceil(monthly_fixed_costs / contribution_per_unit)
        if abs(exact_breakeven - claimed_breakeven_units) > 2:
            violations.append(InvariantViolation(
                rule_id="BREAKEVEN_ARITHMETIC_ERROR",
                severity=InvariantSeverity.ERROR,
                description=(
                    f"Stated break-even volume ({claimed_breakeven_units} units) contradicts exact formula "
                    f"ceil(₹{monthly_fixed_costs:,.2f} / ₹{contribution_per_unit:,.2f} = {exact_breakeven} units)"
                ),
                claimed_value=f"{claimed_breakeven_units} units",
                calculated_value=f"{exact_breakeven} units",
            ))
        return violations

    @staticmethod
    def validate_contingency_reserve(
        items: list[tuple[str, float, float | None]],
        total_budget: float,
        min_pct: float = 3.0,
    ) -> list[InvariantViolation]:
        """Verify that a dedicated contingency reserve line item is present."""
        violations = []
        contingency_items = [
            (name, amt, pct) for name, amt, pct in items
            if any(kw in name.lower() for kw in ("contingency", "emergency", "buffer fund", "unforeseen"))
        ]
        if not contingency_items:
            violations.append(InvariantViolation(
                rule_id="MISSING_CONTINGENCY_RESERVE",
                severity=InvariantSeverity.ERROR,
                description=f"Plan fails to allocate a prudent contingency reserve (minimum {min_pct:.1f}% required).",
                claimed_value="₹0 Contingency",
                calculated_value=f"Minimum {min_pct:.1f}% reserve required",
            ))
        else:
            total_cont = sum(amt for _, amt, _ in contingency_items)
            pct = (total_cont / total_budget) * 100.0 if total_budget > 0 else 0.0
            if pct < (min_pct * 0.9):
                violations.append(InvariantViolation(
                    rule_id="INSUFFICIENT_CONTINGENCY_RESERVE",
                    severity=InvariantSeverity.ERROR,
                    description=f"Contingency reserve (₹{total_cont:,.2f}, {pct:.2f}%) is below minimum required {min_pct:.1f}%.",
                    claimed_value=f"{pct:.2f}%",
                    calculated_value=f"{min_pct:.1f}% required",
                ))
        return violations

    @classmethod
    def scan_text_and_tables(
        cls,
        text: str,
        total_budget: float | None = None,
        authoritative_plan: dict[str, Any] | None = None,
        require_contingency: bool = False,
    ) -> FinancialValidationReport:
        """Scan generated report text and tables for internal financial consistency and delivery integrity."""
        violations: list[InvariantViolation] = []

        # ------------------------------------------------------------------
        # 1. Structural & Syntax Invariants (Malformed JSON, Truncated Markdown)
        # ------------------------------------------------------------------
        items, stated_total, metadata = parse_budget_allocations(
            text, return_metadata=True, read_labelled=authoritative_plan is not None)   # DEF-CC-059 T1

        # DEF-010c: say "I could not find a budget" instead of inventing one. Advisory only:
        # nothing was evaluated, so nothing is claimed to be wrong.
        if not items and not metadata.get("budget_section_found"):
            violations.append(InvariantViolation(
                rule_id="NO_BUDGET_SECTION_FOUND",
                severity=InvariantSeverity.WARNING,
                description=("Could not locate a budget section in the response. "
                             "Allocation invariants were not evaluated."),
                claimed_value="No budget section",
                calculated_value="Not evaluated",
            ))

        if metadata.get("malformed_json"):
            violations.append(InvariantViolation(
                rule_id="MALFORMED_JSON_TABLE",
                severity=InvariantSeverity.ERROR,
                description="Malformed JSON visual table block detected in model output.",
                claimed_value="Malformed JSON block",
                calculated_value="Valid JSON format required",
            ))

        if metadata.get("truncated_table"):
            violations.append(InvariantViolation(
                rule_id="TRUNCATED_MARKDOWN_TABLE",
                severity=InvariantSeverity.ERROR,
                description="Truncated or incomplete Markdown budget table detected in model output.",
                claimed_value="Truncated Markdown table",
                calculated_value="Complete table with data rows required",
            ))

        if metadata.get("multiple_tables"):
            violations.append(InvariantViolation(
                rule_id="CONFLICTING_TABLE_TOTALS",
                severity=InvariantSeverity.ERROR,
                description=(
                    f"Conflicting startup budget tables detected with contradictory totals: "
                    f"{metadata.get('all_table_totals')}"
                ),
                claimed_value=str(metadata.get("all_table_totals")),
                calculated_value="Single unified budget total required",
            ))

        # Check for unverified range items in exact allocation table (Advisory Warning, not hard release block)
        for r_name in metadata.get("has_range_items", []):
            violations.append(InvariantViolation(
                rule_id="UNVERIFIED_RANGE_ALLOCATION",
                severity=InvariantSeverity.ERROR,
                description=f"Line item '{r_name}' specifies an uncommitted range instead of a verified exact outlay.",
                claimed_value="Range allocation",
                calculated_value="Exact integer allocation recommended",
            ))

        # ------------------------------------------------------------------
        # 2. Budget Allocations Table & Split Validation (Adversarial Check)
        # ------------------------------------------------------------------
        effective_budget = total_budget or stated_total

        if items:
            # Check negative budget values
            for item_name, item_amt, _ in items:
                if item_amt < 0:
                    violations.append(InvariantViolation(
                        rule_id="NEGATIVE_BUDGET_VALUE",
                        severity=InvariantSeverity.ERROR,
                        description=f"Allocation '{item_name}' has negative budget value (₹{item_amt:,.2f}). Capital outlay cannot be negative.",
                        claimed_value=f"₹{item_amt:,.2f}",
                        calculated_value="Non-negative outlay required",
                    ))

            # Check zero-value allocations
            for item_name, item_amt, _ in items:
                if item_amt == 0.0:
                    violations.append(InvariantViolation(
                        rule_id="ZERO_VALUE_ALLOCATION",
                        severity=InvariantSeverity.ERROR,
                        description=f"Allocation '{item_name}' is set to ₹0.00. Allocation categories must not have zero funding without explicit justification.",
                        claimed_value="₹0.00",
                        calculated_value="Positive allocation required",
                    ))

            # Duplicate line item detection
            seen_names: set[str] = set()
            for item_name, _, _ in items:
                norm_item = item_name.strip().lower()
                if norm_item in seen_names:
                    violations.append(InvariantViolation(
                        rule_id="DUPLICATE_ALLOCATION_DETECTED",
                        severity=InvariantSeverity.ERROR,
                        description=f"Duplicate allocation category detected: '{item_name}'",
                        claimed_value=item_name,
                        calculated_value="Unique line items required",
                    ))
                seen_names.add(norm_item)

        if items and effective_budget and effective_budget > 0:
            alloc_sum = sum(amount for _, amount, _ in items)
            alloc_sum_inr = to_inr_int(alloc_sum)
            effective_budget_inr = to_inr_int(effective_budget)
            diff = alloc_sum - effective_budget

            # Check for stated total vs sum of line items discrepancy
            if stated_total is not None and abs(stated_total - alloc_sum) >= 0.5:
                violations.append(InvariantViolation(
                    rule_id="STATED_TOTAL_DISCREPANCY",
                    severity=InvariantSeverity.ERROR,
                    description=(
                        f"Stated budget total (₹{stated_total:,.2f}) contradicts the actual arithmetic sum "
                        f"of listed allocations (₹{alloc_sum:,.2f})."
                    ),
                    claimed_value=f"₹{stated_total:,.2f}",
                    calculated_value=f"₹{alloc_sum:,.2f}",
                ))

            # Sum of budget lines vs effective budget (Integer INR precision)
            if abs(diff) >= 0.5:
                if diff < 0:
                    violations.append(InvariantViolation(
                        rule_id="UNALLOCATED_BUDGET_GAP",
                        severity=InvariantSeverity.ERROR,
                        description=(
                            f"Sum of budget allocations (₹{alloc_sum:,.2f}) leaves ₹{abs(diff):,.2f} "
                            f"unallocated from total budget (₹{effective_budget:,.2f})."
                        ),
                        claimed_value=f"₹{effective_budget:,.2f}",
                        calculated_value=f"₹{alloc_sum:,.2f}",
                    ))
                else:
                    violations.append(InvariantViolation(
                        rule_id="BUDGET_OVERALLOCATION",
                        severity=InvariantSeverity.ERROR,
                        description=(
                            f"Sum of budget allocations (₹{alloc_sum:,.2f}) exceeds total budget "
                            f"(₹{effective_budget:,.2f}) by ₹{diff:,.2f}."
                        ),
                        claimed_value=f"₹{effective_budget:,.2f}",
                        calculated_value=f"₹{alloc_sum:,.2f}",
                    ))

                violations.append(InvariantViolation(
                    rule_id="BUDGET_SUM_RECONCILIATION",
                    severity=InvariantSeverity.ERROR,
                    description=f"Sum of budget lines (₹{alloc_sum_inr:,.2f}) does not match total allocated budget (₹{effective_budget_inr:,.2f})",
                    claimed_value=f"₹{effective_budget_inr:,.2f}",
                    calculated_value=f"₹{alloc_sum_inr:,.2f}",
                ))

            # Percentage conservation check (sum of shares == 100.0%)
            pcts = [p for _, _, p in items if p is not None]
            if len(pcts) == len(items) and len(pcts) > 0:
                pct_sum = sum(pcts)
                if abs(pct_sum - 100.0) > 1.0:
                    violations.append(InvariantViolation(
                        rule_id="PERCENTAGE_SUM_MISMATCH",
                        severity=InvariantSeverity.ERROR,
                        description=f"Sum of allocation percentages ({pct_sum:.2f}%) does not equal 100.0%",
                        claimed_value="100.0%",
                        calculated_value=f"{pct_sum:.2f}%",
                    ))

            # Independent validation of line item amount vs percentage
            for item_name, item_amt, item_pct in items:
                if item_pct is not None and effective_budget_inr > 0:
                    expected_pct = (item_amt / effective_budget_inr) * 100.0
                    if abs(expected_pct - item_pct) > 2.0:
                        violations.append(InvariantViolation(
                            rule_id="LINE_ITEM_PERCENTAGE_MISMATCH",
                            severity=InvariantSeverity.ERROR,
                            description=(
                                f"Line item '{item_name}' stated percentage ({item_pct:.2f}%) "
                                f"contradicts amount (₹{item_amt:,.2f} / ₹{effective_budget_inr:,.2f} = {expected_pct:.2f}%)"
                            ),
                            claimed_value=f"{item_pct:.2f}%",
                            calculated_value=f"{expected_pct:.2f}%",
                        ))

            # Check for Contingency Reserve (when required)
            has_contingency = any(
                any(kw in item_name.lower() for kw in ("contingency", "emergency", "buffer fund", "unforeseen"))
                for item_name, _, _ in items
            )
            if require_contingency and not has_contingency and effective_budget_inr >= 50000:
                violations.append(InvariantViolation(
                    rule_id="MISSING_CONTINGENCY_RESERVE",
                    severity=InvariantSeverity.ERROR,
                    description="Budget allocation does not list an explicit contingency reserve line item (minimum 3-5% required).",
                    claimed_value="₹0.00 Contingency",
                    calculated_value="Dedicated contingency reserve required",
                ))

            # Check for Working Capital Reserve
            has_wc = any(
                any(kw in item_name.lower() for kw in ("working capital", "cash reserve", "buffer reserve", "liquid reserve", "operating reserve"))
                for item_name, _, _ in items
            )
            if not has_wc and effective_budget_inr >= 50000:
                violations.append(InvariantViolation(
                    rule_id="MISSING_WORKING_CAPITAL_ALLOCATION",
                    severity=InvariantSeverity.ERROR,
                    description="Startup budget fails to allocate dedicated liquid working capital reserve.",
                    claimed_value="No working capital",
                    calculated_value="Dedicated liquid working capital required",
                ))

            # ------------------------------------------------------------------
            # 3. Contradictory Narrative vs Table Checking
            # ------------------------------------------------------------------
            # Scan narrative text outside table for conflicting allocations
            scoped_section = extract_budget_section(text)
            narrative_text = text.replace(scoped_section, "")
            # Look for claims like "Cart costs ₹50,000" or "allocated ₹45,000 for working capital"
            for item_name, item_amt, _ in items:
                first_word = item_name.split()[0].lower()
                if len(first_word) < 4:
                    continue
                m_narr = re.search(
                    rf"(?i)\b{re.escape(first_word)}\b[^\n.]{{1,60}}?(?:₹|rs\.?|inr)\s*([0-9.,]+)\s*(lakh|lakhs|l|k|crore)?",
                    narrative_text,
                )
                if m_narr:
                    narr_amt = parse_inr_amount(m_narr.group(1), m_narr.group(2) or "")
                    if narr_amt >= 500 and abs(narr_amt - item_amt) > max(100.0, item_amt * 0.10):
                        violations.append(InvariantViolation(
                            rule_id="NARRATIVE_TABLE_CONTRADICTION",
                            severity=InvariantSeverity.ERROR,
                            description=(
                                f"Narrative text claim for '{first_word}' (₹{narr_amt:,.2f}) contradicts "
                                f"the structured budget table outlay (₹{item_amt:,.2f})."
                            ),
                            claimed_value=f"₹{narr_amt:,.2f}",
                            calculated_value=f"₹{item_amt:,.2f}",
                        ))

        # ------------------------------------------------------------------
        # 4. Multi-Dimensional Working Capital & Monthly Burn Validation
        # ------------------------------------------------------------------
        metrics = extract_runway_and_burn_metrics(text)
        wc_val = metrics.get("working_capital")
        if wc_val is None and items:
            for item_name, item_amt, _ in items:
                if any(kw in item_name.lower() for kw in ("working capital", "cash reserve", "buffer reserve", "liquid reserve", "contingency reserve")):
                    wc_val = item_amt
                    break

        claimed_months = metrics.get("claimed_months")
        total_burn_max = metrics.get("total_burn_max")
        total_burn_min = metrics.get("total_burn_min")
        fixed_burn_max = metrics.get("fixed_burn_max")
        fixed_burn_min = metrics.get("fixed_burn_min")

        effective_burn = total_burn_max or fixed_burn_max

        if wc_val and wc_val > 0 and effective_burn and effective_burn > 0:
            actual_total_runway = wc_val / total_burn_max if total_burn_max else None
            actual_fixed_runway = wc_val / fixed_burn_max if fixed_burn_max else None
            best_runway = actual_fixed_runway if actual_fixed_runway is not None else actual_total_runway

            if claimed_months and claimed_months > 0:
                if best_runway is not None and best_runway < (claimed_months * 0.90):
                    shortfall_mult = (
                        (effective_burn * claimed_months) / wc_val if wc_val > 0 else 0.0
                    )
                    burn_desc = (
                        f"total monthly burn of ₹{total_burn_min:,.0f}–₹{total_burn_max:,.0f}/mo"
                        if total_burn_min != total_burn_max and total_burn_min
                        else f"monthly burn of ₹{effective_burn:,.0f}/mo"
                    )
                    violations.append(InvariantViolation(
                        rule_id="WORKING_CAPITAL_RUNWAY_DEFICIT",
                        severity=InvariantSeverity.ERROR,
                        description=(
                            f"Allocated working capital of ₹{wc_val:,.2f} covers only "
                            f"{best_runway:.2f} months of {burn_desc}, violating the claimed "
                            f"{claimed_months:.1f} months coverage (shortfall of {shortfall_mult:.1f}x)."
                        ),
                        claimed_value=f"{claimed_months:.1f} Months",
                        calculated_value=f"{best_runway:.2f} Months",
                    ))
        elif claimed_months and claimed_months >= 3.0 and (not wc_val or wc_val <= 0):
            violations.append(InvariantViolation(
                rule_id="RUNWAY_UNSUPPORTED_BY_RESERVE",
                severity=InvariantSeverity.ERROR,
                description=f"Plan claims {claimed_months:.1f} months of operational runway without allocating a dedicated working capital liquid cash reserve.",
                claimed_value=f"{claimed_months:.1f} Months",
                calculated_value="₹0.00 Reserve",
            ))

        # ------------------------------------------------------------------
        # 5. Consistency with Authoritative Internal Plan (Delivery Integrity)
        # ------------------------------------------------------------------
        if authoritative_plan:
            expected_items = authoritative_plan.get("items", [])
            if expected_items and items:
                # Compare total allocation sum
                exp_total = authoritative_plan.get("total_budget", effective_budget)
                if exp_total and abs(to_inr_int(alloc_sum_inr) - to_inr_int(exp_total)) > max(1, int(exp_total * 0.01)):
                    violations.append(InvariantViolation(
                        rule_id="FINAL_RESPONSE_PLAN_MISMATCH",
                        severity=InvariantSeverity.ERROR,
                        description=(
                            f"Delivered response budget total (₹{alloc_sum_inr:,}) contradicts the "
                            f"validated authoritative internal plan total (₹{to_inr_int(exp_total):,})."
                        ),
                        claimed_value=f"₹{alloc_sum_inr:,}",
                        calculated_value=f"₹{to_inr_int(exp_total):,}",
                    ))

        return FinancialValidationReport(
            is_valid=(len(violations) == 0 or not any(v.severity == InvariantSeverity.ERROR for v in violations)),
            violations=violations,
            reconciled_budget_total=sum(a for _, a, _ in items) if items else (stated_total or total_budget),
            calculated_runway_months=wc_val / fixed_burn_max if (wc_val and fixed_burn_max and fixed_burn_max > 0) else None,
            metrics_found={
                "items_count": len(items),
                "items": items,
                "stated_total": stated_total,
                "working_capital": wc_val,
                "claimed_months": claimed_months,
                "fixed_burn": fixed_burn_max,
                "total_burn": total_burn_max,
            },
        )

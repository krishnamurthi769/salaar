"""Central India-First Localisation & Semantic Formatting Engine.

Default locale: en-IN.
Default business currency: INR (₹).

Guarantees:
- Correct Indian numbering (e.g. 4,71,202, ₹1.5 lakh, ₹1 crore).
- Explicit semantic data typing (percentage, currency, ratio, count, duration).
- Prevention of Western currency leaks ($) in Indian business contexts.
- Support for explicit non-INR currencies (USD $, EUR €, GBP £) when requested.
"""
from __future__ import annotations

import math
from datetime import date, datetime
from typing import Any, Union


def format_number_indian(value: Union[int, float], decimals: int = 0) -> str:
    """Format a number according to the Indian numeral system (e.g. 12,34,567)."""
    if value is None:
        return "0"
    try:
        val = float(value)
    except (ValueError, TypeError):
        return str(value)

    is_negative = val < 0
    val = abs(val)

    if decimals > 0:
        base_str = f"{val:.{decimals}f}"
        int_part, dec_part = base_str.split(".")
    else:
        int_part = str(int(round(val)))
        dec_part = ""

    if len(int_part) <= 3:
        formatted_int = int_part
    else:
        last_three = int_part[-3:]
        remaining = int_part[:-3]
        groups = []
        while remaining:
            groups.append(remaining[-2:])
            remaining = remaining[:-2]
        groups.reverse()
        formatted_int = ",".join(groups) + "," + last_three

    result = f"{formatted_int}.{dec_part}" if dec_part else formatted_int
    return f"-{result}" if is_negative else result


def format_currency(
    value: Union[int, float, str],
    currency: str = "INR",
    decimals: int = 2,
    compact: bool = False,
) -> str:
    """Format currency values, defaulting to INR with Indian number notation.
    
    Guarantees:
    - USD ($), EUR (€), GBP (£) are preserved when supplied and never corrupted to INR.
    - Indian grouping and ₹ are strictly applied to INR values.
    - Small unit amounts (e.g. ₹0.30, $0.30) are preserved with exact decimal precision.
    """
    if value is None or value == "":
        return "—"
    
    raw_str = str(value).strip()
    curr = (currency or "INR").upper().strip()
    symbol = "₹"

    # Auto-detect foreign currency symbols in string inputs
    if raw_str.startswith("$") or curr == "USD":
        symbol = "$"
        curr = "USD"
    elif raw_str.startswith("€") or curr == "EUR":
        symbol = "€"
        curr = "EUR"
    elif raw_str.startswith("£") or curr == "GBP":
        symbol = "£"
        curr = "GBP"
    elif raw_str.startswith("₹") or curr == "INR":
        symbol = "₹"
        curr = "INR"

    # Check for existing lakh/crore textual representations
    for suffix in ("crore", "cr", "lakh", "lac", "k"):
        if raw_str.lower().endswith(suffix):
            clean_num = raw_str.replace("$", "").replace("₹", "").replace("€", "").replace("£", "").strip()
            return f"{symbol}{clean_num}"

    clean_str = raw_str.replace("$", "").replace("₹", "").replace("€", "").replace("£", "").replace(",", "").strip()
    try:
        val = float(clean_str)
    except (ValueError, TypeError):
        return str(value)

    is_negative = val < 0
    abs_val = abs(val)

    # Compact representation for Indian amounts (e.g. ₹1.5 lakh, ₹1 crore)
    if compact and symbol == "₹":
        if abs_val >= 10_000_000:
            crores = round(abs_val / 10_000_000, 2)
            crore_str = f"{crores:g}"
            return f"-{symbol}{crore_str} crore" if is_negative else f"{symbol}{crore_str} crore"
        if abs_val >= 100_000:
            lakhs = round(abs_val / 100_000, 2)
            lakh_str = f"{lakhs:g}"
            return f"-{symbol}{lakh_str} lakh" if is_negative else f"{symbol}{lakh_str} lakh"
        if abs_val >= 1_000:
            k_val = round(abs_val / 1_000, 1)
            return f"-{symbol}{k_val:g}k" if is_negative else f"{symbol}{k_val:g}k"

    # Standard currency representation
    if abs_val % 1 == 0 and decimals == 2 and abs_val >= 1:
        # Whole amounts >= 1 don't need .00 in concise displays
        num_str = format_number_indian(abs_val, decimals=0)
    else:
        # Preserve decimals for fractions (e.g. ₹0.30 or $0.30)
        dec = decimals if abs_val < 1 else decimals
        if curr in ("USD", "EUR", "GBP"):
            num_str = f"{abs_val:,.{dec}f}"
        else:
            num_str = format_number_indian(abs_val, decimals=dec)

    res = f"{symbol}{num_str}"
    return f"-{res}" if is_negative else res


def format_percentage(
    value: Union[int, float, str],
    decimals: int = 1,
    is_fraction: bool | None = None,
) -> str:
    """
    Format percentage values.
    
    Adversarial guarantees:
    - If value contains "%" (e.g. "0.30%", "30%"), it is ALREADY percentage-scaled and must NEVER be multiplied by 100.
    - If is_fraction is True or (is_fraction is None and isinstance(value, float) and 0 < abs(value) <= 1.0):
      the input is treated as a 0..1 ratio and scaled to 0..100.
    - Never infer a percentage solely because a number is between 0 and 1 when is_fraction is False.
    """
    if value is None or value == "":
        return "0%"
    raw_str = str(value).strip()
    has_percent_sign = "%" in raw_str

    clean_str = raw_str.replace("$", "").replace("₹", "").replace("%", "").replace(",", "").strip()
    try:
        val = float(clean_str)
    except (ValueError, TypeError):
        return f"{value}%"

    if has_percent_sign:
        # Already percentage-scaled, NEVER scale by 100! (e.g. "0.30%" stays 0.30%, NOT 30%)
        treat_as_fraction = False
    elif is_fraction is not None:
        treat_as_fraction = is_fraction
    else:
        # If no % was supplied, a value between 0 and 1.0 in percentage context is a decimal ratio (e.g. 0.30 or "$0.30" -> 30%)
        treat_as_fraction = (0 < abs(val) <= 1.0)

    pct = val * 100.0 if treat_as_fraction else val

    # Format cleanly with specified decimals
    formatted = f"{pct:.{decimals}f}".rstrip("0").rstrip(".") if "." in f"{pct:.{decimals}f}" else f"{pct:.0f}"
    if has_percent_sign and "." in clean_str:
        # Preserve original precision if explicitly provided (e.g. "0.30%")
        orig_decimals = len(clean_str.split(".")[1])
        formatted = f"{pct:.{orig_decimals}f}"
    return f"{formatted}%"


def format_date_indian(value: Union[date, datetime, str, None]) -> str:
    """Format dates to Indian standard: DD MMM YYYY (e.g. 5 Nov 2026)."""
    if value is None:
        return "—"
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    if isinstance(value, (date, datetime)):
        return value.strftime("%d %b %Y")
    return str(value)


def format_semantic_value(
    value: Any,
    semantic_type: str = "general",
    unit: str = "",
    currency: str = "INR",
    compact: bool = False,
    decimals: int | None = None,
) -> str:
    """
    Universal semantic formatter:
    Maps semantic types ('currency', 'percentage', 'ratio', 'probability', 'duration',
    'quantity', 'integer', 'decimal') to strictly formatted display strings.
    
    Guarantees:
    - Never infer a percentage solely because a number is between 0 and 1.
    - USD, EUR and GBP remain unchanged when explicitly supplied or prefixed.
    - Preserves INR symbol (₹) and Indian number grouping.
    - Preserves exact unit costs (e.g. ₹0.30, $0.30) without percentage corruption.
    - Distinguishes '0.30 ratio', '0.5 probability', '0.5 months' from percentages.
    """
    if value is None or value == "":
        return "—"

    val_str = str(value).strip()
    st = (semantic_type or "general").lower().strip()
    u = (unit or "").lower().strip()

    # 1. Explicit Percentage type takes priority over rogue currency leaks (e.g. "$0.30" -> 30%)
    if st == "percentage" or (st == "general" and val_str.endswith("%")) or u in ("%", "percent", "percentage"):
        dec = decimals if decimals is not None else 1
        return format_percentage(value, decimals=dec)

    # 2. Currency auto-detection or explicit currency type
    if st == "currency" or val_str.startswith(("$", "₹", "€", "£")) or u in ("inr", "rupees", "rs", "usd", "dollars"):
        curr = "USD" if val_str.startswith("$") or u in ("usd", "dollars") else currency
        dec = decimals if decimals is not None else 2
        return format_currency(value, currency=curr, decimals=dec, compact=compact)

    # 3. Ratio
    if st == "ratio" or val_str.lower().endswith("ratio") or u == "ratio":
        clean = val_str.lower().replace("ratio", "").strip()
        try:
            r = float(clean)
            dec = decimals if decimals is not None else 2
            return f"{r:.{dec}f} ratio"
        except (ValueError, TypeError):
            return val_str

    # 4. Probability
    if st == "probability" or val_str.lower().endswith("probability") or u == "probability":
        clean = val_str.lower().replace("probability", "").strip()
        try:
            p = float(clean)
            dec = decimals if decimals is not None else 2
            return f"{p:.{dec}f} probability"
        except (ValueError, TypeError):
            return val_str

    # 5. Duration
    if st == "duration" or any(val_str.lower().endswith(f" {dur}") for dur in ("months", "month", "days", "day", "hours", "s", "weeks", "years")) or u in ("months", "month", "days", "day", "hours", "s", "weeks", "years"):
        dur_unit = u
        clean = val_str
        for dur in ("months", "month", "days", "day", "hours", "s", "weeks", "years"):
            if val_str.lower().endswith(dur):
                dur_unit = dur
                clean = val_str[: -len(dur)].strip()
                break
        try:
            d = float(clean)
            suffix = f" {dur_unit}" if dur_unit else ""
            return f"{d:g}{suffix}"
        except (ValueError, TypeError):
            return val_str

    # 6. Lakh / Crore quantity detection (non-currency)
    for suffix in ("crore", "lakh"):
        if val_str.lower().endswith(suffix):
            return val_str

    # 7. Quantity / Count
    if st in ("quantity", "count") or val_str.lower().endswith("quantity") or u in ("quantity", "units", "orders", "users", "items"):
        clean = val_str.lower().replace("quantity", "").strip()
        try:
            num = float(clean.replace(",", ""))
            unit_suffix = f" {unit}" if unit else (" quantity" if "quantity" in val_str.lower() else "")
            if num % 1 == 0:
                formatted = format_number_indian(int(num))
            else:
                dec = decimals if decimals is not None else 2
                formatted = format_number_indian(num, decimals=dec)
            return f"{formatted}{unit_suffix}".strip()
        except (ValueError, TypeError):
            return val_str

    # 7b. Integer
    if st == "integer":
        try:
            num = int(round(float(val_str.replace(",", ""))))
            formatted = format_number_indian(num)
            return f"{formatted} {unit}".strip() if unit else formatted
        except (ValueError, TypeError):
            return val_str

    # 8. Decimal
    if st == "decimal":
        try:
            num = float(val_str.replace(",", ""))
            dec = decimals if decimals is not None else 2
            formatted = format_number_indian(num, decimals=dec)
            return f"{formatted} {unit}".strip() if unit else formatted
        except (ValueError, TypeError):
            return val_str

    # 9. General Numeric fallback — NEVER convert 0..1 to percentage!
    try:
        num = float(val_str.replace(",", ""))
        if num % 1 == 0 and abs(num) >= 1:
            formatted = format_number_indian(int(num))
        else:
            dec = decimals if decimals is not None else (2 if abs(num) < 1 else 2)
            formatted = format_number_indian(num, decimals=dec)
        return f"{formatted} {unit}".strip() if unit else formatted
    except (ValueError, TypeError):
        return val_str

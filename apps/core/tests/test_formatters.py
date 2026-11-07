"""Regression tests for central India-first formatting and semantic localisation."""
import pytest
from datetime import date
from apps.core.formatters import (
    format_number_indian,
    format_currency,
    format_percentage,
    format_date_indian,
    format_semantic_value,
)


def test_indian_number_grouping():
    """Verify comma placement: 1,00,000 and 4,71,202."""
    assert format_number_indian(1000) == "1,000"
    assert format_number_indian(25000) == "25,000"
    assert format_number_indian(100000) == "1,00,000"
    assert format_number_indian(471202) == "4,71,202"
    assert format_number_indian(10000000) == "1,00,00,000"
    assert format_number_indian(1234567.89, decimals=2) == "12,34,567.89"


def test_inr_currency_formatting():
    """Verify INR symbol and Indian grouping."""
    assert format_currency(1000) == "₹1,000"
    assert format_currency(25000) == "₹25,000"
    assert format_currency(1500000) == "₹15,00,000"
    assert format_currency(471202) == "₹4,71,202"


def test_compact_inr_currency():
    """Verify compact lakhs and crores: ₹1.5 lakh, ₹1 crore."""
    assert format_currency(150000, compact=True) == "₹1.5 lakh"
    assert format_currency(500000, compact=True) == "₹5 lakh"
    assert format_currency(10000000, compact=True) == "₹1 crore"
    assert format_currency(25000000, compact=True) == "₹2.5 crore"
    assert format_currency(50000, compact=True) == "₹50k"


def test_explicit_usd_and_foreign_currencies():
    """Verify USD, EUR, and GBP are supported when explicitly specified."""
    assert format_currency(1500, currency="USD", decimals=2) == "$1,500"
    assert format_currency(24.50, currency="USD", decimals=2) == "$24.50"
    assert format_currency(100, currency="EUR") == "€100"
    assert format_currency(50, currency="GBP") == "£50"


def test_percentage_formatting_and_fraction_scaling():
    """
    CRITICAL: 0.30 fraction must become 30% (not $0.30).
    30 or 18.5 should become 30% and 18.5%.
    """
    assert format_percentage(0.30) == "30%"
    assert format_percentage(0.25) == "25%"
    assert format_percentage(0.15) == "15%"
    assert format_percentage(30) == "30%"
    assert format_percentage(18.5) == "18.5%"
    assert format_percentage(100) == "100%"


def test_semantic_dispatcher_fixes_dollar_leakage():
    """
    When semantic_type is percentage, an input value of 0.30 MUST render as 30%,
    even if the raw display had mistakenly included '$'.
    """
    # Fixes the screenshot bug where Food & packaging showed $0.30
    assert format_semantic_value(0.30, semantic_type="percentage") == "30%"
    assert format_semantic_value(0.25, semantic_type="percentage") == "25%"
    assert format_semantic_value("$0.30", semantic_type="percentage") == "30%"
    assert format_semantic_value(30, semantic_type="percentage", unit="%") == "30%"


def test_semantic_dispatcher_currency_and_units():
    """Verify currency, ratio, and duration semantic types."""
    assert format_semantic_value(60000, semantic_type="currency") == "₹60,000"
    assert "ratio" in format_semantic_value(1.75, semantic_type="ratio")
    assert "14.2" in format_semantic_value(14.2, semantic_type="duration", unit="s")
    assert "months" in format_semantic_value(6, semantic_type="duration", unit="months")


def test_adversarial_formatting_cases():
    """
    Mandatory Phase 06.3 Adversarial Suite:
    ₹0.30, $0.30, 0.30%, 30%, 0.30 ratio, ₹30,000, $30,000, 1.5 lakh, 1 crore, 0.5 months, 0.5 probability.
    """
    # 1. ₹0.30: INR currency fraction (30 paise) must NEVER become $0.30 or 30%
    res_inr_frac = format_semantic_value("₹0.30", semantic_type="currency")
    assert res_inr_frac == "₹0.30"
    assert "$" not in res_inr_frac
    assert "%" not in res_inr_frac

    # 2. $0.30: USD currency fraction (30 cents) must NEVER become ₹0.30 or 30%
    res_usd_frac = format_semantic_value("$0.30", semantic_type="currency")
    assert res_usd_frac == "$0.30"
    assert "₹" not in res_usd_frac
    assert "%" not in res_usd_frac

    # 3. 0.30%: Already percentage-scaled (0.3%), must NEVER scale by 100 to 30%
    res_small_pct = format_semantic_value("0.30%", semantic_type="percentage")
    assert res_small_pct == "0.30%" or res_small_pct == "0.3%"
    assert res_small_pct != "30%"

    # 4. 30%: Percentage value
    res_pct = format_semantic_value("30%", semantic_type="percentage")
    assert res_pct == "30%"

    # 5. 0.30 ratio: Ratio must NEVER be corrupted into 30% or currency
    res_ratio = format_semantic_value(0.30, semantic_type="ratio")
    assert "ratio" in res_ratio
    assert "%" not in res_ratio
    assert "$" not in res_ratio
    assert "₹" not in res_ratio

    # 6. ₹30,000: INR currency with Indian grouping
    res_inr_large = format_semantic_value("₹30,000", semantic_type="currency")
    assert res_inr_large == "₹30,000"

    # 7. $30,000: USD currency preserved
    res_usd_large = format_semantic_value("$30,000", semantic_type="currency")
    assert res_usd_large == "$30,000"

    # 8. 1.5 lakh: Preserved as ₹1.5 lakh (currency) and 1.5 lakh (quantity)
    assert format_semantic_value("1.5 lakh", semantic_type="currency") == "₹1.5 lakh"
    assert format_semantic_value(150000, semantic_type="currency", compact=True) == "₹1.5 lakh"
    assert format_semantic_value("1.5 lakh", semantic_type="quantity") == "1.5 lakh"

    # 9. 1 crore: Preserved as ₹1 crore (currency) and 1 crore (quantity)
    assert format_semantic_value("1 crore", semantic_type="currency") == "₹1 crore"
    assert format_semantic_value(10000000, semantic_type="currency", compact=True) == "₹1 crore"
    assert format_semantic_value("1 crore", semantic_type="quantity") == "1 crore"

    # 10. 0.5 months: Duration must NEVER become 50%
    res_dur = format_semantic_value("0.5 months", semantic_type="duration", unit="months")
    assert res_dur == "0.5 months"
    assert "%" not in res_dur

    # 11. 0.5 probability: Probability must NEVER become 50%
    res_prob = format_semantic_value(0.5, semantic_type="probability")
    assert "probability" in res_prob
    assert "%" not in res_prob

    # 12. General decimal: Never infer percentage solely because 0 < v <= 1
    res_gen = format_semantic_value(0.42, semantic_type="general")
    assert "%" not in res_gen
    assert res_gen == "0.42"


def test_indian_date_formatting():
    """Verify DD MMM YYYY formatting: 5 Nov 2026."""
    d = date(2026, 11, 5)
    assert format_date_indian(d) == "05 Nov 2026"
    assert format_date_indian("2026-11-05") == "05 Nov 2026"

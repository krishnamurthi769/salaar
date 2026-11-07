"""Tests for deterministic startup runway calculator covering all Phase 06.1 test cases."""
import pytest
from apps.agents.tools import get, ToolError


def test_positive_net_burn():
    """Cash 15L, burn 2.5L, rev 1L -> net burn 1.5L -> 10.0 months."""
    tool = get("runway_calculator")
    res = tool.execute({"cash_balance": 1500000, "monthly_burn": 250000, "monthly_revenue": 100000})
    assert res["runway_months"] == 10.0
    assert res["net_monthly_burn"] == 150000.0
    assert res["has_six_months_runway"] is True
    assert res["status"] == "warning"  # between 6 and 12 months
    assert any("pegged at" in a for a in res["assumptions"])


def test_zero_net_burn():
    """Expenses equal revenues -> indefinite runway."""
    tool = get("runway_calculator")
    res = tool.execute({"cash_balance": 1000000, "monthly_burn": 200000, "monthly_revenue": 200000})
    assert res["runway_months"] == 999.0
    assert res["status"] == "profitable_or_breakeven"
    assert res["has_six_months_runway"] is True


def test_negative_net_burn_profitable():
    """Revenues exceed expenses -> net burn negative -> indefinite runway."""
    tool = get("runway_calculator")
    res = tool.execute({"cash_balance": 500000, "monthly_burn": 100000, "monthly_revenue": 150000})
    assert res["runway_months"] == 999.0
    assert res["status"] == "profitable_or_breakeven"
    assert res["net_monthly_burn"] == -50000.0


def test_zero_cash_balance():
    """Zero cash balance -> critical immediately."""
    tool = get("runway_calculator")
    res = tool.execute({"cash_balance": 0, "monthly_burn": 100000, "monthly_revenue": 20000})
    assert res["runway_months"] == 0.0
    assert res["status"] == "critical"
    assert res["has_six_months_runway"] is False


def test_missing_revenue():
    """No revenue provided -> assumes ₹0.00 baseline."""
    tool = get("runway_calculator")
    res = tool.execute({"cash_balance": 1200000, "monthly_burn": 200000})
    assert res["runway_months"] == 6.0
    assert res["monthly_revenue"] == 0.0
    assert any("pre-revenue baseline" in a for a in res["assumptions"])


def test_missing_expenses():
    """No expenses provided -> burn is 0 -> net burn <= 0."""
    tool = get("runway_calculator")
    res = tool.execute({"cash_balance": 1000000, "monthly_revenue": 50000})
    assert res["runway_months"] == 999.0
    assert res["status"] == "profitable_or_breakeven"


def test_one_time_capex_deduction():
    """Cash 20L, Capex 5L -> Effective cash 15L. Burn 3L, rev 1.5L -> Net burn 1.5L -> 10 months."""
    tool = get("runway_calculator")
    res = tool.execute({
        "cash_balance": 2000000,
        "one_time_capex": 500000,
        "monthly_burn": 300000,
        "monthly_revenue": 150000,
    })
    assert res["cash_balance"] == 1500000.0  # effective cash after capex
    assert res["runway_months"] == 10.0
    assert any("CapEx of ₹500,000.00 deducted" in a for a in res["assumptions"])


def test_capex_exceeds_cash():
    """Capex greater than available cash -> cash <= 0 -> critical."""
    tool = get("runway_calculator")
    res = tool.execute({
        "cash_balance": 300000,
        "one_time_capex": 500000,
        "monthly_burn": 50000,
    })
    assert res["cash_balance"] == -200000.0
    assert res["runway_months"] == 0.0
    assert res["status"] == "critical"


def test_variable_monthly_expenses_simulation():
    """Cash 5L. Month 1 net burn: 1.5L (rem 3.5L), Month 2 net burn: 2.0L (rem 1.5L), Month 3 net burn: 2.0L (exhausted)."""
    tool = get("runway_calculator")
    res = tool.execute({
        "cash_balance": 500000,
        "variable_expenses": [150000, 200000, 200000],
        "monthly_revenue": 0,
    })
    assert "monthly_trajectory" in res
    assert len(res["monthly_trajectory"]) == 3
    # 2 full months (3.5L spent, 1.5L remaining), then 1.5L / 2.0L = 0.8 month -> total ~2.8 months
    assert res["runway_months"] == 2.8
    assert res["status"] == "critical"


def test_indian_unit_phrasing_normalization():
    """Handles strings like '₹15 Lakh', '₹1.5 Lakh', '50k', 'Rs. 2 Crore'."""
    tool = get("runway_calculator")
    res = tool.execute({
        "cash_balance": "₹15 Lakh",
        "monthly_burn": "Rs. 2.5 lakh",
        "monthly_revenue": "100k",
    })
    # 15,00,000 cash; 2,50,000 burn; 1,00,000 rev -> net burn 1,50,000 -> 10 months
    assert res["cash_balance"] == 1500000.0
    assert res["monthly_burn"] == 250000.0
    assert res["monthly_revenue"] == 100000.0
    assert res["runway_months"] == 10.0


def test_invalid_unit_raises_error():
    """Invalid non-numeric string causes ToolError."""
    tool = get("runway_calculator")
    with pytest.raises(ToolError):
        tool.execute({"cash_balance": "unlimited_money", "monthly_burn": 100000})

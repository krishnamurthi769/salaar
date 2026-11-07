with open("apps/ops/financial_invariants.py", "r", encoding="utf-8") as f:
    text = f.read()

# 1. Add prefixes to skip in colon parsing
old_prefixes = '"note", "summary", "conclusion", "objective", "verdict",'
new_prefixes = '"note", "summary", "conclusion", "objective", "verdict", "the bottom line", "bottom line", "your money split", "headline",'
assert old_prefixes in text, "old_prefixes not found"
text = text.replace(old_prefixes, new_prefixes, 1)

# 2. Add validate_daily_to_monthly_revenue to FinancialInvariantValidator
target_pos = "class FinancialInvariantValidator:"
revenue_validator_code = '''class FinancialInvariantValidator:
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
'''

old_validator_class = 'class FinancialInvariantValidator:\n    """Deterministic validation of financial models, blueprints and delivered final responses."""'
assert old_validator_class in text, "old_validator_class not found"
text = text.replace(old_validator_class, revenue_validator_code.strip(), 1)

with open("apps/ops/financial_invariants.py", "w", encoding="utf-8") as f:
    f.write(text)

print("Updated apps/ops/financial_invariants.py successfully")

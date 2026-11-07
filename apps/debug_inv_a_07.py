import sys
sys.path.insert(0, "D:/salaardev/salaar-agent-wall/salaar")
from apps.ops.financial_invariants import parse_budget_allocations, FinancialInvariantValidator

user_facing_text = """
    The bottom line: ₹80,000 is tight.
    Your money split:
    - Cart: ₹35,000 (43.75%)
    - Stock: ₹12,000 (15.00%)
    - Working Capital: ₹20,000 (25.00%)
    Total: ₹80,000.
"""

items, tot = parse_budget_allocations(user_facing_text)
print("Items:", items)
print("Tot:", tot)

report = FinancialInvariantValidator.scan_text_and_tables(user_facing_text, total_budget=80000.0)
print("Violations:")
for v in report.violations:
    print(" ", v.rule_id, v.description)

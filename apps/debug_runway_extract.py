import sys
sys.path.insert(0, "D:/salaardev/salaar-agent-wall/salaar")
from apps.ops.financial_invariants import extract_runway_and_burn_metrics

narrative = """
**Recurring Monthly Operating Expenses**
Fixed Monthly Burn: ₹45,000/month (rent, baker salary, utilities).
Total Monthly Burn: ₹1,80,000/month (including ₹1,35,000 variable ingredient costs).
Working Capital Reserve: ₹1,75,000 (kept aside for fixed overhead).
Working Capital Runway: Exactly 3.89 months of fixed burn coverage.
"""

m = extract_runway_and_burn_metrics(narrative)
print("wc:", m["working_capital"])
print("fixed_burn_max:", m["fixed_burn_max"])
print("total_burn_max:", m["total_burn_max"])
print("claimed_months:", m["claimed_months"])

import re

narrative = """
**Recurring Monthly Operating Expenses**
Fixed Monthly Burn: ₹45,000/month (rent, baker salary, utilities).
Total Monthly Burn: ₹1,80,000/month (including ₹1,35,000 variable ingredient costs).
Working Capital Reserve: ₹1,75,000 (kept aside for fixed overhead).
Working Capital Runway: Exactly 3.89 months of fixed burn coverage.
"""

burn_m = re.search(
    r"(?i)(?:total\s*monthly\s*burn|monthly\s*burn|total\s*monthly\s*expenses|total\s*monthly\s*operating\s*burn)[\s|:*`₹rs\.inr]*([0-9.,]+)(?:\s*[–-]\s*(?:inr|rs\.?|₹)?\s*([0-9.,]+))?\s*(lakh|lakhs|l|k|crore)?",
    narrative,
)
print("burn_m matched text:", burn_m.group(0).encode('ascii', 'ignore').decode())
print("group 1:", burn_m.group(1))

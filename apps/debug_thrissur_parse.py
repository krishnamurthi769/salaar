import sys
sys.path.insert(0, "D:/salaardev/salaar-agent-wall/salaar")
import json
from apps.ops.financial_invariants import parse_budget_allocations, extract_runway_and_burn_metrics

with open('C:/Users/mkstu/.gemini/antigravity/brain/ce26a87a-d3f9-433c-aade-f0f7a2fa302b/browser_verification/phase06_3_7_2/results.json', encoding='utf-8') as f:
    data = json.load(f)

text = data[0]['assistantText']
items, stated_total = parse_budget_allocations(text)
print("Stated total:", stated_total)
print("Items count:", len(items))
for it in items:
    print("  ", it)
print("Sum of items:", sum(it[1] for it in items))

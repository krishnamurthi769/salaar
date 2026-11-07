import json
import re

text = '''```table
{"title":"Mandatory Startup Budget Allocation (Total: ₹700,000 — 100.0% Closed)","columns":["Capital Allocation Category","Budget (₹)","% of Total","Specific Detail"],"rows":[["Specialized Commercial Baking & Ovens Equipment","₹245,000","35.00%","Deck ovens, planetary mixer, proofer, baking trays & stainless worktables"],["Commercial Premises Fit-Out, Exhaust & Display","₹140,000","20.00%","Ventilation exhaust hood, front glass display counters, floor washdown tiling"],["Initial Raw Materials, Ingredients & Packaging","₹70,000","10.00%","Flour, butter, yeast, chocolate, packaging boxes, and cake boards"],["Municipal Trade Permit, FSSAI & Commercial Power Sanction","₹35,000","5.00%","FSSAI state registration, Thrissur Municipal Corporation Trade Permit, KSEB commercial tariff"],["Pre-Launch Marketing & Hyperlocal Sampling","₹35,000","5.00%","Sampling boxes for neighborhood catchments, local Instagram ads & launch signage"],["Dedicated Working Capital Liquid Reserve","₹175,000","25.00%","Protected cash reserve covering fixed monthly rent and baker wages"],["Total Startup Capital Outlay","₹700,000","100.0%","100% Reconciled with zero mathematical variance"]]}
```'''

def parse_json_table(t):
    items = []
    stated_total = None
    for m in re.finditer(r"```table\s*(\{.*?\})\s*```", t, re.DOTALL):
        try:
            data = json.loads(m.group(1))
            rows = data.get("rows", [])
            for r in rows:
                if len(r) >= 2:
                    name = str(r[0])
                    amt_str = str(r[1])
                    pct_str = str(r[2]) if len(r) > 2 else ""
                    is_total = bool(re.search(r"\b(total|sum|grand\s*total)\b", name, re.I))
                    amt = float(re.sub(r"[^\d.]", "", amt_str)) if re.search(r"\d", amt_str) else None
                    pct = float(re.sub(r"[^\d.]", "", pct_str)) if re.search(r"\d", pct_str) else None
                    if is_total:
                        stated_total = amt
                    elif amt is not None:
                        items.append((name, amt, pct))
        except Exception as e:
            print("Err:", e)
    return items, stated_total

items, tot = parse_json_table(text)
print("Items:", len(items))
for it in items:
    print(" ", it)
print("Stated total:", tot)
print("Sum:", sum(it[1] for it in items))

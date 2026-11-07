with open("apps/ops/financial_invariants.py", "r", encoding="utf-8") as f:
    text = f.read()

# 1. parse_inr_amount multiplier check
old_lakh = 'elif "lakh" in text or "lacs" in text or "lac" in text or re.search(r"\\b[lL]\\b", text):'
new_lakh = 'elif "lakh" in text or "lacs" in text or "lac" in text or re.search(r"(?:\\b[lL]\\b|\\d\\s*[lL]\\b)", text):'
assert old_lakh in text, "old_lakh not found"
text = text.replace(old_lakh, new_lakh, 1)

# 2. strict integer diff check
old_diff = 'if abs(diff) > max(1.0, effective_budget * 0.005):'
new_diff = 'if abs(diff) >= 1.0:'
assert old_diff in text, "old_diff not found"
text = text.replace(old_diff, new_diff, 1)

# 3. burn_m regex without matching fixed monthly burn
old_burn_re = 'burn_m = re.search(\n        r"(?i)(?:total\\s*monthly\\s*burn|monthly\\s*burn|total\\s*monthly\\s*expenses|total\\s*monthly\\s*operating\\s*burn)[\s|:*`₹rs\.inr]*([0-9.,]+)(?:\\s*[–-]\\s*(?:inr|rs\\.?|₹)?\\s*([0-9.,]+))?\\s*(lakh|lakhs|l|k|crore)?",\n        text,\n    )'
new_burn_re = 'burn_m = re.search(\n        r"(?i)(?:total\\s*monthly\\s*operating\\s*burn|total\\s*monthly\\s*burn|total\\s*monthly\\s*expenses|(?<!fixed\\s)monthly\\s*burn)[\s|:*`₹rs\.inr]*([0-9.,]+)(?:\\s*[–-]\\s*(?:inr|rs\\.?|₹)?\\s*([0-9.,]+))?\\s*(lakh|lakhs|l|k|crore)?",\n        text,\n    )'

# Let's replace burn_m safely
import re
text = re.sub(
    r'burn_m = re\.search\(\s*r"\(\?i\)\(\?:total\\s\*monthly\\s\*burn\|monthly\\s\*burn\|total\\s\*monthly\\s\*expenses\|total\\s\*monthly\\s\*operating\\s\*burn\)',
    'burn_m = re.search(\n        r"(?i)(?:total\\s*monthly\\s*operating\\s*burn|total\\s*monthly\\s*burn|total\\s*monthly\\s*expenses|(?<!fixed\\s)monthly\\s*burn)',
    text
)

with open("apps/ops/financial_invariants.py", "w", encoding="utf-8") as f:
    f.write(text)

print("Updated apps/ops/financial_invariants.py")

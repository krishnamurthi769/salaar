with open("apps/ops/financial_invariants.py", "r", encoding="utf-8") as f:
    text = f.read()

target = 'r"(?i)(?:total\\s*monthly\\s*burn|monthly\\s*burn|total\\s*monthly\\s*expenses|total\\s*monthly\\s*operating\\s*burn)'
replacement = 'r"(?i)(?:total\\s*monthly\\s*operating\\s*burn|total\\s*monthly\\s*burn|total\\s*monthly\\s*expenses|(?<!fixed\\s)monthly\\s*burn)'

assert target in text, "target string not found"
text = text.replace(target, replacement, 1)

with open("apps/ops/financial_invariants.py", "w", encoding="utf-8") as f:
    f.write(text)

print("Successfully replaced burn_m pattern")

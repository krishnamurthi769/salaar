with open("apps/ops/financial_invariants.py", "r", encoding="utf-8") as f:
    text = f.read()

target = 'elif re.search(r"\\bk\\b|thousand", text):'
replacement = 'elif re.search(r"(?:\\bk\\b|\\d\\s*k\\b|thousand)", text):'
assert target in text, "target not found"
text = text.replace(target, replacement, 1)

with open("apps/ops/financial_invariants.py", "w", encoding="utf-8") as f:
    f.write(text)

print("Updated k parsing regex in apps/ops/financial_invariants.py")

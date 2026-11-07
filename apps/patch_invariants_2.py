with open("apps/ops/financial_invariants.py", "r", encoding="utf-8") as f:
    text = f.read()

target1 = 'elif "lakh" in text or "lacs" in text or "lac" in text or re.search(r"\\b[lL]\\b", text):'
replace1 = 'elif "lakh" in text or "lacs" in text or "lac" in text or re.search(r"(?:[0-9.]+\\s*[lL]\\b|\\b[lL]\\b)", text):'
assert target1 in text, "target1 not found"
text = text.replace(target1, replace1, 1)

target2 = 'if stated_total is not None and abs(stated_total - alloc_sum) > max(1.0, alloc_sum * 0.005):'
replace2 = 'if stated_total is not None and abs(stated_total - alloc_sum) >= 1.0:'
assert target2 in text, "target2 not found"
text = text.replace(target2, replace2, 1)

target3 = 'if abs(diff) > max(1.0, effective_budget * 0.005):'
replace3 = 'if abs(diff) >= 1.0:'
assert target3 in text, "target3 not found"
text = text.replace(target3, replace3, 1)

with open("apps/ops/financial_invariants.py", "w", encoding="utf-8") as f:
    f.write(text)

print("Updated lines in apps/ops/financial_invariants.py successfully")

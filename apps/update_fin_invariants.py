import sys

with open("apps/ops/financial_invariants.py", "r", encoding="utf-8") as f:
    text = f.read()

old_parse_fn_start = """def parse_budget_allocations(text: str) -> tuple[list[tuple[str, float, float | None]], float | None]:
    \"\"\"Extract line items (name, amount, percentage) and stated total from markdown tables or bullet lists.
    
    Scoped strictly to the startup budget section to avoid conflating monthly OpEx or projections.
    \"\"\"
    items: list[tuple[str, float, float | None]] = []
    stated_total: float | None = None

    scoped_text = extract_budget_section(text)
    lines = scoped_text.strip().split("\\n")"""

new_parse_fn_start = """def parse_budget_allocations(text: str) -> tuple[list[tuple[str, float, float | None]], float | None]:
    \"\"\"Extract line items (name, amount, percentage) and stated total from JSON tables, markdown tables, or bullet lists.
    
    Scoped strictly to the startup budget section to avoid conflating monthly OpEx or projections.
    \"\"\"
    import json
    items: list[tuple[str, float, float | None]] = []
    stated_total: float | None = None

    scoped_text = extract_budget_section(text)

    # 1. First check for JSON visual table blocks (```table { ... } ```)
    for m in re.finditer(r"```table\s*(\{.*?\})\s*```", scoped_text if scoped_text != text else text, re.DOTALL):
        try:
            data = json.loads(m.group(1))
            header_str = (data.get("title", "") + " " + " ".join(data.get("columns", []))).lower()
            if any(h in header_str for h in ("monthly", "opex", "burn", "waterfall", "cash flow")):
                continue
            rows = data.get("rows", [])
            for r in rows:
                if len(r) >= 2:
                    name = str(r[0]).strip()
                    amt_str = str(r[1]).strip()
                    pct_str = str(r[2]).strip() if len(r) > 2 else ""
                    is_total = bool(re.search(r"\\b(total|sum|grand\\s*total)\\b", name, re.I))
                    amt = parse_inr_amount(amt_str)
                    pct = None
                    m_pct = re.search(r"(\\d+(?:\\.\\d+)?)\\s*%", pct_str)
                    if m_pct:
                        try:
                            pct = float(m_pct.group(1))
                        except ValueError:
                            pass
                    if amt >= 500:
                        if is_total:
                            stated_total = amt
                        else:
                            items.append((name, amt, pct))
            if items:
                return items, stated_total
        except Exception:
            pass

    lines = scoped_text.strip().split("\\n")"""

assert old_parse_fn_start in text, "old_parse_fn_start not found in apps/ops/financial_invariants.py"
text = text.replace(old_parse_fn_start, new_parse_fn_start, 1)

with open("apps/ops/financial_invariants.py", "w", encoding="utf-8") as f:
    f.write(text)

print("Successfully updated parse_budget_allocations in apps/ops/financial_invariants.py")

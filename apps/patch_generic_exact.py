with open('apps/missions/engine.py', 'r', encoding='utf-8') as f:
    text = f.read()

target = """| Capital Allocation Category | Budget (₹) | % of Total | Specific Detail |
|---|---:|---:|---|
{table_rows}
| **Total Startup Capital Outlay** | **₹{budget:,}** | **100.0%** | **100% Reconciled with zero mathematical variance** |"""

replacement = """| Capital Allocation Category | Budget (₹) | % of Total | Specific Detail |
|---|---:|---:|---|
{table_rows}
{total_row_md}

*All invariants verify internal mathematical consistency. {ev_summary['summary_text']}*"""

if target in text:
    text = text.replace(target, replacement, 1)
    print("Replaced generic blueprint total successfully!")

with open('apps/missions/engine.py', 'w', encoding='utf-8') as f:
    f.write(text)

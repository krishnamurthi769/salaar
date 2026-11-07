with open('apps/missions/engine.py', 'r', encoding='utf-8') as f:
    text = f.read()

# Tea stall
old_tea = """{table_rows}
| **Total Startup Capital** | **₹{budget:,}** | **100.0%** | **Reconciled with zero mathematical variance** |"""
new_tea = """{table_rows}
{total_row_md}

*All invariants verify internal mathematical consistency. {ev_summary['summary_text']}*"""
if old_tea in text:
    text = text.replace(old_tea, new_tea)
    print("Replaced old_tea")

# Bakery
old_bak = """{table_rows}
| **Total Capital Commitment** | **₹{budget:,}** | **100.0%** | **Reconciled with zero discrepancy** |"""
new_bak = """{table_rows}
{total_row_md}

*All invariants verify internal mathematical consistency. {ev_summary['summary_text']}*"""
if old_bak in text:
    text = text.replace(old_bak, new_bak)
    print("Replaced old_bak")

with open('apps/missions/engine.py', 'w', encoding='utf-8') as f:
    f.write(text)

print("Updated tea and bakery blueprints.")

with open('apps/missions/engine.py', 'r', encoding='utf-8') as f:
    text = f.read()

target = '| **Total Startup Capital** | **₹{budget:,}** | **100.0%** | **100% Reconciled with zero mathematical variance** |'
replacement = '{total_row_md}\\n\\n*All invariants verify internal mathematical consistency. {ev_summary[\'summary_text\']}*'

if target in text:
    text = text.replace(target, replacement, 1)
    print("Replaced tea stall total successfully!")

with open('apps/missions/engine.py', 'w', encoding='utf-8') as f:
    f.write(text)

with open('apps/missions/engine.py', 'r', encoding='utf-8') as f:
    c = f.read()

# Update _cloud_kitchen_calibrated_blueprint
old_ckc = """    table_rows = "\\n".join(
        f"| {name} | ₹{amt:,} | {pct:.1f}% | {purpose} |"
        for name, amt, pct, purpose in alloc
    )"""

new_ckc = """    is_hyd = "hyderabad" in loc.lower()
    table_rows, total_row, summary, _ = build_tiered_allocations(alloc, is_hyderabad=is_hyd)"""

if old_ckc in c:
    c = c.replace(old_ckc, new_ckc, 1)
    print("Replaced old_ckc")

old_ckc_tot = """| **Total Startup Capital Outlay** | **₹{budget:,}** | **100.0%** | **Reconciled with zero mathematical variance** |"""
new_ckc_tot = """{total_row}\\n\\n*All invariants verify internal mathematical consistency. {summary['summary_text']}*"""
if old_ckc_tot in c:
    c = c.replace(old_ckc_tot, new_ckc_tot, 1)
    print("Replaced old_ckc_tot")

# And update _digital_agency_blueprint
old_da = """    table_rows = "\\n".join(
        f"| {name} | ₹{amt:,} | {pct:.1f}% | {purpose} |"
        for name, amt, pct, purpose in alloc
    )"""

new_da = """    is_hyd = False
    table_rows, total_row, summary, _ = build_tiered_allocations(alloc, is_hyderabad=is_hyd)"""

if old_da in c:
    c = c.replace(old_da, new_da, 1)
    print("Replaced old_da")

old_da_tot = """| **Total Startup Capital** | **₹{budget:,}** | **100.0%** | **100% Reconciled** |"""
new_da_tot = """{total_row}\\n\\n*All invariants verify internal mathematical consistency. {summary['summary_text']}*"""
if old_da_tot in c:
    c = c.replace(old_da_tot, new_da_tot, 1)
    print("Replaced old_da_tot")

with open('apps/missions/engine.py', 'w', encoding='utf-8') as f:
    f.write(c)

print("Patch 2 complete.")

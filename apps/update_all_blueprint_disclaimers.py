with open('apps/missions/engine.py', 'r', encoding='utf-8') as f:
    text = f.read()

# 1. In _cloud_kitchen_calibrated_blueprint
old_ckc_table = """{table_rows}
| **Total Startup Commitment** | **₹{budget:,}** | **100.0%** | **Reconciled with zero discrepancy** |"""
new_ckc_table = """{table_rows}
{total_row}

*All invariants verify internal mathematical consistency. {summary['summary_text']}*"""
text = text.replace(old_ckc_table, new_ckc_table)

# 2. In _tea_stall_blueprint
old_tea_table = """{table_rows}
| **Total Startup Capital** | **₹{budget:,}** | **100.0%** | **Reconciled with zero mathematical variance** |"""
new_tea_table = """{table_rows}
{total_row}

*All invariants verify internal mathematical consistency. {summary['summary_text']}*"""
text = text.replace(old_tea_table, new_tea_table)

# 3. In _tailoring_unit_blueprint
old_tailor_table = """{table_rows}
| **Total Capital Outlay** | **₹{budget:,}** | **100.0%** | **100% Reconciled** |"""
new_tailor_table = """{table_rows}
{total_row_md}

*All invariants verify internal mathematical consistency. {ev_summary['summary_text']}*"""
text = text.replace(old_tailor_table, new_tailor_table)

# 4. In _bakery_blueprint
old_bakery_table = """{table_rows}
| **Total Initial Capital** | **₹{budget:,}** | **100.0%** | **100% Reconciled** |"""
new_bakery_table = """{table_rows}
{total_row}

*All invariants verify internal mathematical consistency. {summary['summary_text']}*"""
text = text.replace(old_bakery_table, new_bakery_table)

# 5. In _generic_business_blueprint
old_gen_table = """{table_rows}
| **Total Startup Capital Outlay** | **₹{int(budget):,}** | **100.0%** | **100% Reconciled with zero mathematical variance** |"""
new_gen_table = """{table_rows}
{total_row_md}

*All invariants verify internal mathematical consistency. {ev_summary['summary_text']}*"""
text = text.replace(old_gen_table, new_gen_table)

with open('apps/missions/engine.py', 'w', encoding='utf-8') as f:
    f.write(text)

print("Updated blueprint disclaimers successfully!")

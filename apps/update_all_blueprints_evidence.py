with open('apps/missions/engine.py', 'r', encoding='utf-8') as f:
    content = f.read()

# Let's inspect each blueprint function
blueprint_funcs = [
    '_tea_stall_blueprint',
    '_tailoring_unit_blueprint',
    '_bakery_blueprint',
    '_digital_agency_blueprint',
    '_cloud_kitchen_calibrated_blueprint',
    '_generic_business_blueprint',
]

for fn in blueprint_funcs:
    start_pos = content.find(f'def {fn}(')
    if start_pos == -1:
        print(f"Function {fn} not found!")
        continue
    # find next function
    next_def = content.find('\ndef ', start_pos + 10)
    fn_body = content[start_pos:next_def] if next_def != -1 else content[start_pos:]
    
    # Check if build_tiered_allocations is called
    if 'build_tiered_allocations(' not in fn_body:
        # Replace the manual table_rows construction in this function
        old_table = """    table_rows = "\\n".join(
        f"| {name} | ₹{amt:,} | {pct:.2f}% | {purpose} |"
        for name, amt, pct, purpose in alloc
    )"""
        new_table = """    is_hyd = "hyderabad" in loc.lower()
    table_rows, total_row, summary, _ = build_tiered_allocations(alloc, is_hyderabad=is_hyd)"""
        if old_table in fn_body:
            fn_body_new = fn_body.replace(old_table, new_table)
            content = content[:start_pos] + fn_body_new + (content[next_def:] if next_def != -1 else "")
            print(f"Patched table_rows in {fn}")
        else:
            print(f"Could not find old_table in {fn}")

with open('apps/missions/engine.py', 'w', encoding='utf-8') as f:
    f.write(content)

print("All blueprint functions checked.")

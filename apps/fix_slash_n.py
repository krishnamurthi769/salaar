with open('apps/missions/engine.py', 'r', encoding='utf-8') as f:
    text = f.read()

text = text.replace('{total_row_md}\\n\\n*All invariants verify internal mathematical consistency.', '{total_row_md}\n\n*All invariants verify internal mathematical consistency.')
text = text.replace('{total_row}\\n\\n*All invariants verify internal mathematical consistency.', '{total_row}\n\n*All invariants verify internal mathematical consistency.')

with open('apps/missions/engine.py', 'w', encoding='utf-8') as f:
    f.write(text)

print("Fixed literal \\n\\n in blueprint strings.")

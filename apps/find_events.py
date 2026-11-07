import re

with open('frontend/assets/chat.js', 'r', encoding='utf-8') as f:
    text = f.read()

for m in re.finditer(r'(case\s+[\'"][a-zA-Z_]+[\'"]\s*:)', text):
    start = max(0, m.start() - 20)
    end = min(len(text), m.end() + 80)
    print(text[start:end].replace('\n', ' '))

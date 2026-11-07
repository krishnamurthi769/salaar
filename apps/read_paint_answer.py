import sys

with open('frontend/assets/chat.js', 'r', encoding='utf-8') as f:
    lines = f.readlines()

for i, l in enumerate(lines):
    if 'function paintAnswer' in l:
        print(f"paintAnswer starts at {i+1}")
        for j in range(i, min(len(lines), i + 60)):
            sys.stdout.buffer.write(f"{j+1}: {lines[j]}".encode('utf-8'))
        break

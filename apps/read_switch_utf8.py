import sys

with open('frontend/assets/chat.js', 'r', encoding='utf-8') as f:
    lines = f.readlines()

for j in range(1290, min(len(lines), 1400)):
    sys.stdout.buffer.write(f"{j+1}: {lines[j]}".encode('utf-8'))

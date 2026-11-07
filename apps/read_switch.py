with open('frontend/assets/chat.js', 'r', encoding='utf-8') as f:
    lines = f.readlines()

for i, l in enumerate(lines):
    if 'switch (event)' in l:
        print(f"Switch starts at line {i+1}")
        for j in range(i, min(len(lines), i + 250)):
            print(f"{j+1}: {lines[j]}", end='')
        break

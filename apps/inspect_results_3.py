import json
import sys

with open("C:/Users/mkstu/.gemini/antigravity/brain/ce26a87a-d3f9-433c-aade-f0f7a2fa302b/browser_verification/phase06_3_7_3/results.json", "r", encoding="utf-8") as f:
    data = json.load(f)

for item in data:
    sys.stdout.buffer.write(f"\n==================================================\n".encode("utf-8"))
    sys.stdout.buffer.write(f"Scenario {item['id']}: {item['name']} (Budget: ₹{item['budget']:,})\n".encode("utf-8"))
    sys.stdout.buffer.write(f"Screenshot: {item['screenshot']}\n".encode("utf-8"))
    sys.stdout.buffer.write(f"Text length: {len(item['assistantText'])} chars\n".encode("utf-8"))
    sys.stdout.buffer.write(f"Tables count: {item['tablesCount']}\n".encode("utf-8"))
    if item['tables']:
        sys.stdout.buffer.write(f"First table sample rows ({len(item['tables'][0])} rows):\n".encode("utf-8"))
        for row in item['tables'][0][:4]:
            sys.stdout.buffer.write(f"  {row}\n".encode("utf-8"))
    sys.stdout.buffer.write(f"Deliverables count: {len(item['deliverables'])}\n".encode("utf-8"))
    sys.stdout.buffer.write(f"Text Preview: {item['assistantText'][:250]}...\n".encode("utf-8"))

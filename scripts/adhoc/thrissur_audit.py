import sys
sys.path.insert(0, "D:/salaardev/salaar-agent-wall/salaar")
import json
from apps.ops.financial_invariants import FinancialInvariantValidator

with open('C:/Users/mkstu/.gemini/antigravity/brain/ce26a87a-d3f9-433c-aade-f0f7a2fa302b/browser_verification/phase06_3_7_2/results.json', encoding='utf-8') as f:
    data = json.load(f)

thrissur_text = data[0]['assistantText']
report = FinancialInvariantValidator.scan_text_and_tables(thrissur_text, total_budget=700000)

sys.stdout.buffer.write(f"Passed: {report.passed}\n".encode('utf-8'))
sys.stdout.buffer.write(f"Violations count: {len(report.violations)}\n".encode('utf-8'))
for v in report.violations:
    sys.stdout.buffer.write(f"  [{v.severity}] {v.rule_id}: {v.description}\n".encode('utf-8'))
sys.stdout.buffer.write("Metrics found:\n".encode('utf-8'))
sys.stdout.buffer.write(f"  Items count: {report.metrics_found.get('items_count')}\n".encode('utf-8'))
for item in report.metrics_found.get("items", []):
    sys.stdout.buffer.write(f"     {item}\n".encode('utf-8'))
sys.stdout.buffer.write(f"  Stated total: {report.metrics_found.get('stated_total')}\n".encode('utf-8'))

import sys
sys.path.insert(0, "D:/salaardev/salaar-agent-wall/salaar")
from apps.ops.financial_invariants import FinancialInvariantValidator

with open("apps/thrissur_run.txt", "r", encoding="utf-8") as f:
    text = f.read()

# Extract token portion
tokens_text = text.split("=== TOKENS (1017) ===")[-1]
report = FinancialInvariantValidator.scan_text_and_tables(tokens_text, total_budget=700000)

sys.stdout.buffer.write(f"Passed: {report.passed}\n".encode("utf-8"))
sys.stdout.buffer.write(f"Violations count: {len(report.violations)}\n".encode("utf-8"))
for v in report.violations:
    sys.stdout.buffer.write(f"  [{v.severity}] {v.rule_id}: {v.description}\n".encode("utf-8"))
sys.stdout.buffer.write("Metrics found:\n".encode("utf-8"))
sys.stdout.buffer.write(f"  Items count: {report.metrics_found.get('items_count')}\n".encode("utf-8"))
for item in report.metrics_found.get("items", []):
    sys.stdout.buffer.write(f"     {item}\n".encode("utf-8"))
sys.stdout.buffer.write(f"  Stated total: {report.metrics_found.get('stated_total')}\n".encode("utf-8"))
sys.stdout.buffer.write(f"  Working capital: {report.metrics_found.get('working_capital')}\n".encode("utf-8"))
sys.stdout.buffer.write(f"  Fixed burn: {report.metrics_found.get('fixed_burn')}\n".encode("utf-8"))
sys.stdout.buffer.write(f"  Claimed months: {report.metrics_found.get('claimed_months')}\n".encode("utf-8"))

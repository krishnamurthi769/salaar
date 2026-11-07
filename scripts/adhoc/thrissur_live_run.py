import os
import sys

sys.path.insert(0, "D:/salaardev/salaar-agent-wall/salaar")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
import django
django.setup()

from apps.pipeline.pipeline import ChatPipeline
from apps.accounts.models import User
from apps.ops.financial_invariants import FinancialInvariantValidator

user = User.objects.first()
pipeline = ChatPipeline()

prompts = [
    ("Thrissur", "I want to start a small bakery in Thrissur, Kerala, with a budget of ₹7 lakh. Give me a practical 90-day launch plan, including setup costs, working capital, monthly expenses, break-even analysis and regulatory considerations."),
]

for name, p in prompts:
    tokens = []
    events = []
    for ev, data in pipeline.run(p, owner=user):
        events.append((ev, data))
        if ev == "token":
            tokens.append(data.get("text", ""))

    full_text = "".join(tokens)
    with open(f"apps/{name.lower()}_run.txt", "w", encoding="utf-8") as f:
        f.write("=== EVENTS ===\n")
        for ev, data in events:
            if ev != "token":
                f.write(f"[{ev}]: {data}\n")
        f.write(f"\n=== TOKENS ({len(tokens)}) ===\n")
        f.write(full_text)
    
    print(f"=== {name} COMPLETE ===")
    print("Tokens length:", len(full_text))
    
    # Run scan_text_and_tables on the exact generated text
    report = FinancialInvariantValidator.scan_text_and_tables(full_text, total_budget=700000)
    print("Validator Passed:", report.passed)
    print("Violations:", len(report.violations))
    for v in report.violations:
        print(f"  [{v.severity}] {v.rule_id}: {v.description}")

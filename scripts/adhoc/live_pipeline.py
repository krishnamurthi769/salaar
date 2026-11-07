import os
import sys

sys.path.insert(0, "D:/salaardev/salaar-agent-wall/salaar")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
import django
django.setup()

from apps.pipeline.pipeline import ChatPipeline
from apps.accounts.models import User

user = User.objects.first()
pipeline = ChatPipeline()

prompts = [
    ("Nashik", "I want to start a commercial hydroponic farm in Nashik with a budget of ₹10 lakh. Give me a practical 90-day plan covering growing equipment, polyhouse lease, nutrient stock, monthly operating burn, runway and regulatory compliance.")
]

for name, p in prompts:
    tokens = []
    events = []
    for ev, data in pipeline.run(p, owner=user):
        events.append((ev, data))
        if ev == "token":
            tokens.append(data.get("text", ""))
    
    full_text = "".join(tokens)
    with open("apps/nashik_run.txt", "w", encoding="utf-8") as f:
        f.write(f"=== EVENTS ===\n")
        for ev, data in events:
            if ev != "token":
                f.write(f"[{ev}]: {data}\n")
        f.write(f"\n=== TOKENS ({len(tokens)}) ===\n")
        f.write(full_text)
    print("Done writing apps/nashik_run.txt! Total chars:", len(full_text))

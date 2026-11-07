import sys
import os

sys.path.insert(0, "D:/salaardev/salaar-agent-wall/salaar")
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.test")

from apps.pipeline.idempotency import DistributedIdempotencyGuard

if __name__ == "__main__":
    storage_dir = sys.argv[1]
    key = sys.argv[2]
    payload = sys.argv[3]
    guard = DistributedIdempotencyGuard(storage_dir=storage_dir)
    decision = guard.acquire(key, payload, ttl_seconds=15)
    if decision.allowed:
        print("ACQUIRED")
        sys.exit(0)
    else:
        print(f"REJECTED:{decision.status}")
        sys.exit(1)

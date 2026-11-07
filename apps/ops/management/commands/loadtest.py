"""A load harness with SLO assertions.

`python manage.py loadtest --requests 400 --concurrency 8`

It measures the **framework** path — guardrail, intent, planning, agent graph and
streaming — with the deterministic provider, so the numbers describe our own
overhead rather than a vendor's latency. Point `LLM_*` at a real provider to
include model time; the SLO then describes the whole request.
"""
from __future__ import annotations

import statistics
import threading
import time

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.pipeline.pipeline import ChatPipeline

QUESTION = ("Analyse the market for a food delivery startup in Hyderabad with a 5 lakh "
            "budget and give me a 90 day plan")


class Command(BaseCommand):
    help = "Run a load test against the pipeline and assert the SLOs."

    def add_arguments(self, parser):
        parser.add_argument("--requests", type=int, default=200)
        parser.add_argument("--concurrency", type=int, default=8)

    def handle(self, *args, **options):
        total = options["requests"]
        concurrency = options["concurrency"]
        latencies: list[float] = []
        failures = 0
        lock = threading.Lock()

        def worker(count: int) -> None:
            nonlocal failures
            pipeline = ChatPipeline(agents_enabled=False, metering_enabled=False,
                                    persist_enabled=False)
            local: list[float] = []
            local_failures = 0
            for _ in range(count):
                started = time.perf_counter()
                try:
                    events = list(pipeline.run(QUESTION))
                    if not any(event == "token" for event, _ in events):
                        local_failures += 1
                except Exception:  # noqa: BLE001 - a failure is a datum, not a crash
                    local_failures += 1
                local.append((time.perf_counter() - started) * 1000)
            with lock:
                latencies.extend(local)
                failures += local_failures

        per_worker = max(1, total // concurrency)
        threads = [threading.Thread(target=worker, args=(per_worker,)) for _ in range(concurrency)]

        started = time.perf_counter()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        elapsed = time.perf_counter() - started

        count = len(latencies)
        if not count:
            raise SystemExit("No requests completed.")

        ordered = sorted(latencies)
        def pct(p: float) -> float:
            return ordered[min(len(ordered) - 1, int(round((p / 100) * (len(ordered) - 1))))]

        error_rate = failures / count
        p50, p95, p99 = pct(50), pct(95), pct(99)
        throughput = count / elapsed if elapsed else 0

        self.stdout.write(f"requests      {count}")
        self.stdout.write(f"concurrency   {concurrency}")
        self.stdout.write(f"error rate    {error_rate:.4f}")
        self.stdout.write(f"throughput    {throughput:.1f} req/s")
        self.stdout.write(f"latency p50   {p50:.1f} ms")
        self.stdout.write(f"latency p95   {p95:.1f} ms")
        self.stdout.write(f"latency p99   {p99:.1f} ms")
        self.stdout.write(f"mean          {statistics.mean(ordered):.1f} ms")

        budget = settings.SLO_P95_LATENCY_MS
        allowed_errors = settings.SLO_ERROR_RATE
        passed = p95 <= budget and error_rate <= allowed_errors
        self.stdout.write("")
        self.stdout.write(
            f"SLO p95<={budget}ms and error_rate<={allowed_errors}: "
            f"{'PASS' if passed else 'FAIL'}"
        )
        if not passed:
            raise SystemExit(1)

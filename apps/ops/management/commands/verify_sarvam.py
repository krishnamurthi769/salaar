"""python manage.py verify_sarvam — does the real API answer the way we assume?"""
from __future__ import annotations

import json

from django.core.management.base import BaseCommand

from apps.ops.verify import CHECKS, run


class Command(BaseCommand):
    help = "Make one real call per Sarvam capability and report what came back."

    def add_arguments(self, parser):
        parser.add_argument("--only", nargs="*", choices=sorted(CHECKS),
                            help="check only these capabilities")
        parser.add_argument("--json", action="store_true", help="machine-readable output")
        parser.add_argument("--probe", action="store_true",
                            help="find which chat payload field the API rejects")

    def handle(self, *args, **options):
        if options.get("probe"):
            from apps.ops.verify import probe_chat

            self.stdout.write("\n  Probing /chat/completions, one field at a time\n")
            winner = None
            for label, _status, error in probe_chat():
                if not error:
                    self.stdout.write(self.style.SUCCESS(f"  OK    {label}"))
                    winner = winner or label
                else:
                    self.stdout.write(self.style.ERROR(f"  FAIL  {label}"))
                    self.stdout.write(f"        {error}")
            self.stdout.write("")
            if winner:
                self.stdout.write(self.style.SUCCESS(
                    f"  Accepted with: {winner}"))
            else:
                self.stdout.write(self.style.ERROR(
                    "  Nothing was accepted — the problem is not a payload field.\n"
                    "  Check the model name and the base URL."))
            return

        report = run(options.get("only"))

        if options["json"]:
            self.stdout.write(json.dumps({
                "healthy": report.healthy,
                "passed": report.passed,
                "failed": report.failed,
                "skipped": report.skipped_count,
                "results": [r.__dict__ for r in report.results],
            }, indent=2))
            raise SystemExit(0 if report.healthy else 1)

        if report.skipped_count:
            from apps.ops.verify import diagnose, where_it_looked

            self.stdout.write(self.style.WARNING(
                "\nNo Sarvam key found. Every check skipped.\n"
            ))
            self.stdout.write("  Looked in:")
            for line in where_it_looked():
                self.stdout.write(f"    · {line}")
            self.stdout.write(f"\n  Most likely cause:\n    {diagnose()}\n")
            self.stdout.write(
                "  .env lives beside manage.py — the project root, not the .venv folder.\n"
                "  .env.example is a template and is never read.\n"
            )
            return

        self.stdout.write("\n  Real Sarvam API — one call per capability\n")
        for result in report.results:
            mark = self.style.SUCCESS("PASS") if result.ok else self.style.ERROR("FAIL")
            self.stdout.write(f"  {mark}  {result.capability:16} {result.latency_ms:>5}ms  "
                              f"{result.detail}")
            if result.sample:
                clean_sample = str(result.sample).encode("ascii", "replace").decode("ascii")
                self.stdout.write(f"        -> {clean_sample!r}")

        self.stdout.write("")
        if report.healthy:
            self.stdout.write(self.style.SUCCESS(
                f"  all {report.passed} capabilities answered."
            ))
        else:
            self.stdout.write(self.style.ERROR(
                f"  {report.failed} of {len(report.results)} failed."
            ))
        raise SystemExit(0 if report.healthy else 1)

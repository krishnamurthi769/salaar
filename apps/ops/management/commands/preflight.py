"""`python manage.py preflight` — the deployment gate.

Exits non-zero if any check fails, so it can gate a release pipeline and a
container's start command alike.
"""
from django.core.management.base import BaseCommand

from apps.ops.preflight import run_checks


class Command(BaseCommand):
    help = "Verify that this build is fit to serve traffic."

    def handle(self, *args, **options):
        results = run_checks()
        width = max(len(r.name) for r in results)
        for result in results:
            mark = "ok  " if result.ok else "FAIL"
            self.stdout.write(f"[{mark}] {result.name.ljust(width)}  {result.detail}")

        failed = [r for r in results if not r.ok]
        self.stdout.write("")
        if failed:
            self.stderr.write(f"{len(failed)} check(s) failed — refusing to serve traffic.")
            raise SystemExit(1)
        self.stdout.write(f"all {len(results)} checks passed")

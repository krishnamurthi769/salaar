"""Is this installation complete and current?

Almost every "I cannot see the feature" report has the same three causes: the folder is an
older copy, the browser cached the JavaScript, or the server is running from somewhere else.
This command answers all three in one screen so nobody has to guess.
"""
from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

#: Files that must exist for the product to be the version it claims to be. Each is here
#: because at some point it was missing and the symptom looked like a bug.
EXPECTED = [
    ("frontend/index.html", "the chat screen"),
    ("apps/ops/alerts.py", "alerting"),
    ("apps/ops/verify.py", "the live API verifier"),
    ("apps/routines/deadlines.py", "check-ins"),
    ("apps/knowledge/index.py", "document search"),
    ("apps/missions/engine.py", "missions and approval"),
    ("apps/organisations/models.py", "tenant isolation"),
    ("frontend/assets/theme.css", "the design tokens"),
]


class Command(BaseCommand):
    help = "Check that this installation is complete and current."

    def handle(self, *args, **options):
        root = Path(settings.BASE_DIR)
        self.stdout.write(self.style.MIGRATE_HEADING(f"\n  Salaar doctor — {root}\n"))

        missing = 0
        for relative, purpose in EXPECTED:
            path = root / relative
            if path.exists():
                self.stdout.write(f"  {self.style.SUCCESS('OK  ')} {relative}")
            else:
                missing += 1
                self.stdout.write(
                    f"  {self.style.ERROR('MISS')} {relative}  — {purpose}")

        self.stdout.write("")
        if missing:
            self.stdout.write(self.style.ERROR(
                f"  {missing} file(s) missing. This folder is an OLDER copy of the project.\n"
                f"  Extract the latest salaar-agent-wall.zip over it, then run this again.\n"
            ))
            return

        # The screens a person can actually open.
        screens = sorted(p.name for p in (root / "frontend").glob("*.html"))
        self.stdout.write(f"  Screens: {', '.join(screens)}\n")
        self.stdout.write(self.style.SUCCESS(
            "  Everything is here. If a screen still looks old, the browser cached it:\n"
            "  press Ctrl+Shift+R (Cmd+Shift+R on a Mac) on that page.\n"
        ))

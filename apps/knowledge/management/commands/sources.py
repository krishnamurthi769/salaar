"""`python manage.py sources` — what is configured, and how it last behaved."""
from django.core.management.base import BaseCommand

from apps.knowledge.sources import source_report, sync_from_settings


class Command(BaseCommand):
    help = "List the configured knowledge sources."

    def add_arguments(self, parser):
        parser.add_argument("--sync", action="store_true",
                            help="Upsert sources from KNOWLEDGE_SOURCES first.")

    def handle(self, *args, **options):
        if options["sync"]:
            result = sync_from_settings()
            self.stdout.write(
                f"synced {result['created']} created, {result['updated']} updated"
            )

        rows = source_report()
        if not rows:
            self.stdout.write("No sources are configured.")
            self.stdout.write("")
            self.stdout.write(
                "Add entries to KNOWLEDGE_SOURCES in your environment (see .env.example), "
                "or create them in the admin. Until one is registered, freshness means "
                "'dated and honest', not 'refreshed'."
            )
            return

        width = max(len(r["name"]) for r in rows)
        for row in rows:
            state = "enabled" if row["enabled"] else "disabled"
            self.stdout.write(
                f"{row['name'].ljust(width)}  {row['kind'].ljust(9)}  {state.ljust(8)}  "
                f"{row['last_status'].ljust(7)}  docs={row['last_documents']}  "
                f"{row['last_run_at'] or 'never'}"
            )
            if row["last_error"]:
                self.stdout.write(f"{' ' * width}  error: {row['last_error']}")

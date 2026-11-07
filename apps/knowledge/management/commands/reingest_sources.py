"""`python manage.py reingest_sources` — refresh the configured live sources.

With sources configured it fetches them, versions what changed and skips what did
not. With none configured it reports what has gone stale, so the gap is visible in
the logs rather than silent.
"""
from django.core.management.base import BaseCommand

from apps.knowledge.models import KnowledgeSource
from apps.knowledge.sources import refresh_all, stale_documents, sync_from_settings


class Command(BaseCommand):
    help = "Refresh configured live sources, or report what has gone stale."

    def add_arguments(self, parser):
        parser.add_argument("--source", action="append", dest="names",
                            help="Refresh only this source (repeatable).")
        parser.add_argument("--list-stale", action="store_true",
                            help="Only report stale documents; do not fetch.")
        parser.add_argument("--sync", action="store_true",
                            help="Upsert sources from KNOWLEDGE_SOURCES first.")

    def handle(self, *args, **options):
        if options["sync"]:
            sync_from_settings()

        configured = KnowledgeSource.objects.filter(enabled=True).count()

        if options["list_stale"] or not configured:
            stale = stale_documents()
            if not configured:
                self.stdout.write(
                    "No live sources are configured (Decision D10 is open). "
                    "See `python manage.py sources`."
                )
            self.stdout.write(f"{len(stale)} document(s) past the freshness window:")
            for document in stale[:20]:
                self.stdout.write(f"  {document.source_date:%Y-%m-%d}  {document.title}")
            return

        summary = refresh_all(names=options.get("names"))
        self.stdout.write(
            f"{summary['sources']} source(s): {summary['created']} created, "
            f"{summary['updated']} updated, {summary['unchanged']} unchanged, "
            f"{summary['failed']} failed item(s)"
        )
        for result in summary["results"]:
            if result["error"]:
                self.stderr.write(f"  {result['source']}: {result['error']}")

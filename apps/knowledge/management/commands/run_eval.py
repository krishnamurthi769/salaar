"""Run the retrieval evaluation harness: `python manage.py run_eval`."""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from apps.knowledge.evaluation import run_evaluation


class Command(BaseCommand):
    help = "Run the retrieval evaluation against the golden set."

    def add_arguments(self, parser):
        parser.add_argument("--k", type=int, default=3)
        parser.add_argument("--email", default="eval@salaar.local")

    def handle(self, *args, **options):
        User = get_user_model()
        owner, _ = User.objects.get_or_create(
            email=options["email"], defaults={"full_name": "Evaluation"}
        )
        report = run_evaluation(owner, k=options["k"])
        summary = report.as_dict()
        for case in report.cases:
            mark = "PASS" if case.hit else "MISS"
            self.stdout.write(f"[{mark}] {case.query} -> {case.retrieved}")
        self.stdout.write("")
        self.stdout.write(
            f"recall@{report.k}={summary['recall']} "
            f"precision@1={summary['precision_at_1']} "
            f"precision@{report.k}={summary['precision_at_k']} "
            f"mrr={summary['mrr']} passed={summary['passed']}"
        )
        if not summary["passed"]:
            raise SystemExit(1)

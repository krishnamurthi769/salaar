"""Management command to execute the Phase 04 Sarvam and Indic Intelligence Benchmark.

Usage:
    python manage.py run_sarvam_benchmark               # runs benchmark on configured provider
    python manage.py run_sarvam_benchmark --live        # forces real Sarvam API check
    python manage.py run_sarvam_benchmark --json        # outputs full JSON
    python manage.py run_sarvam_benchmark --output path # writes report to file
"""
from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.llm.providers.sarvam import SarvamProvider
from apps.llm.sarvam_eval import (
    CANONICAL_CROSS_LANGUAGE_BENCHMARK,
    STARTUP_INDIC_BENCHMARK,
    SarvamMultilingualEvaluator,
)
from apps.ops.verify import _key, _model, _provider_config


class Command(BaseCommand):
    help = "Run the Phase 05 Sarvam and Indic Intelligence Benchmark with 6-dimensional scoring."

    def add_arguments(self, parser):
        parser.add_argument("--live", action="store_true", help="Force live execution against Sarvam API")
        parser.add_argument("--canonical", action="store_true", help="Run the Canonical Cross-Language Consistency Benchmark")
        parser.add_argument("--json", action="store_true", help="Output machine-readable JSON report")
        parser.add_argument("--output", type=str, default="", help="File path to save the JSON benchmark report")

    def handle(self, *args, **options):
        import sys
        if hasattr(sys.stdout, "reconfigure"):
            try:
                sys.stdout.reconfigure(encoding="utf-8")
            except Exception:
                pass

        api_key = _key()
        config = _provider_config()
        base_url = config.get("base_url", "https://api.sarvam.ai/v1")
        model = _model(config) or "sarvam-105b"

        if not api_key:
            self.stdout.write(self.style.ERROR("No Sarvam API key found in settings or .env."))
            raise SystemExit(1)

        is_canonical = options.get("canonical", False)
        dataset = CANONICAL_CROSS_LANGUAGE_BENCHMARK if is_canonical else STARTUP_INDIC_BENCHMARK
        title = "PHASE 05 CANONICAL CROSS-LANGUAGE CONSISTENCY" if is_canonical else "PHASE 05 MULTI-DIMENSIONAL INDIC BENCHMARK"

        self.stdout.write(self.style.NOTICE(f"\n--- INITIATING {title} ---"))
        self.stdout.write(f"  Target Provider : Sarvam AI")
        self.stdout.write(f"  Base URL        : {base_url}")
        self.stdout.write(f"  Model           : {model}")
        self.stdout.write(f"  Test Items      : {len(dataset)} scenarios across 6 languages\n")

        provider = SarvamProvider(api_key=api_key, base_url=base_url, timeout=60.0)
        evaluator = SarvamMultilingualEvaluator(provider=provider, default_model=model)

        report = evaluator.run_benchmark(dataset=dataset)

        output_path = options.get("output") or (
            Path(settings.BASE_DIR) / "evals" / "quality" / (
                "sarvam_canonical_cross_language_results.json" if is_canonical else "sarvam_indic_benchmark_results.json"
            )
        )
        try:
            Path(output_path).parent.mkdir(parents=True, exist_ok=True)
            with open(output_path, "w", encoding="utf-8") as f:
                f.write(report.to_json())
            self.stdout.write(self.style.SUCCESS(f"\nSaved benchmark results to {output_path}"))
        except Exception as exc:
            self.stdout.write(self.style.WARNING(f"\nCould not write results file: {exc}"))

        if options["json"]:
            self.stdout.write(report.to_json())
        else:
            self.stdout.write(self.style.SUCCESS(
                f"\nBenchmark Complete: {report.passed_evals}/{report.total_evals} Passed "
                f"({report.pass_rate}% Pass Rate) | Avg Score: {report.average_composite_score}/100 | "
                f"Avg Latency: {report.average_latency_ms:.1f} ms | Total Cost: INR {report.total_cost_inr:.4f}\n"
                f"Production Tiers: {report.meets_threshold_count} Meets Benchmark Threshold, "
                f"{report.preliminary_count} Preliminary, {report.remediation_required_count} Remediation\n"
            ))

            self.stdout.write(
                f"{'ID':<15} {'LANG':<7} {'LATENCY':>9} {'COST':>10} {'INTENT':>7} {'CALC':>6} "
                f"{'FACT':>6} {'LANG':>6} {'SCORE':>6} {'STATUS':<26}"
            )
            self.stdout.write("-" * 104)
            for res in report.results:
                tier_color = self.style.SUCCESS if res.production_tier == "MEETS_BENCHMARK_THRESHOLD" else self.style.WARNING
                self.stdout.write(
                    f"{res.item_id:<15} {res.language:<7} {res.latency_ms:>7.0f}ms "
                    f"INR {res.cost_inr:>6.3f} {res.scorecard.intent_accuracy:>6.2f} "
                    f"{res.scorecard.calculation_accuracy:>5.2f} {res.scorecard.factual_accuracy:>5.2f} "
                    f"{res.scorecard.language_quality:>5.2f} {res.composite_score:>5.1f} "
                    f"{tier_color(res.production_tier):<26}"
                )

        if report.pass_rate < 80.0:
            raise SystemExit(1)

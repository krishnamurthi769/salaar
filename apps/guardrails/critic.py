"""SALAAR Multi-Dimensional Critic Agent (Phase 06.3.7).

Evaluates generated answers and deliverables across:
1. Evidence Integrity & Grounding
2. Business Sector & Model Consistency
3. Geographic Consistency
4. Deterministic Financial Invariant Reconciliation
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from enum import Enum

from apps.knowledge.applicability import ApplicabilityAssessment, ApplicabilityStatus
from apps.ops.financial_invariants import FinancialInvariantValidator, FinancialValidationReport, InvariantViolation
from apps.pipeline.business_context import BusinessContext

logger = logging.getLogger("salaar.critic")


class CriticVerdict(str, Enum):
    PASS = "PASS"
    WARNING = "WARNING"
    BLOCK = "BLOCK"


@dataclass
class CriticFinding:
    dimension: str  # "financial", "geography", "business_model", "evidence_integrity"
    severity: str   # "ERROR", "WARNING", "INFO"
    issue: str
    detail: str
    suggested_correction: str | None = None


@dataclass
class CriticEvaluation:
    verdict: CriticVerdict
    passed: bool
    findings: list[CriticFinding] = field(default_factory=list)
    financial_report: FinancialValidationReport | None = None
    summary_rationale: str = ""

    def as_dict(self) -> dict:
        return {
            "verdict": self.verdict.value,
            "passed": self.passed,
            "findings_count": len(self.findings),
            "findings": [
                {
                    "dimension": f.dimension,
                    "severity": f.severity,
                    "issue": f.issue,
                    "detail": f.detail,
                }
                for f in self.findings
            ],
            "summary": self.summary_rationale,
        }


class CriticAgent:
    """Multi-dimensional verification engine."""

    @classmethod
    def evaluate(
        cls,
        text: str,
        *,
        context: BusinessContext,
        applicability: ApplicabilityAssessment | None = None,
        total_budget: float | None = None,
        authoritative_plan: dict | None = None,
        deliverables: list[str] | None = None,
        task_type: str | None = None,
        goal: str = "",
    ) -> CriticEvaluation:
        findings: list[CriticFinding] = []
        text_lower = text.lower()

        # -------------------------------------------------------------
        # 1. Geographic Consistency Check
        # -------------------------------------------------------------
        if context.geo:
            stated_city = context.geo.normalized_name.lower()
            # If user said Bengaluru, check for unauthorized Hyderabad leaks
            if "bengaluru" in stated_city or "bangalore" in stated_city:
                if any(kw in text_lower for kw in ("ghmc", "kondapur", "madhapur", "tsbpass", "telangana")):
                    findings.append(CriticFinding(
                        dimension="geography",
                        severity="ERROR",
                        issue="Geographic Contamination Detected",
                        detail=f"Business is located in Bengaluru, but response cites Hyderabad/Telangana bodies (GHMC/Kondapur/Madhapur)",
                        suggested_correction="Use BBMP (Bruhat Bengaluru Mahanagara Palike) and Bengaluru catchments (Koramangala/HSR Layout).",
                    ))

            # If user said Tiruppur / Kanchipuram (Tamil Nadu), check for Telangana leaks
            if stated_city in ("tiruppur", "kanchipuram", "chennai", "coimbatore"):
                if "telangana" in text_lower or "ghmc" in text_lower:
                    findings.append(CriticFinding(
                        dimension="geography",
                        severity="ERROR",
                        issue="State Jurisdiction Mismatch",
                        detail=f"Business is located in Tamil Nadu ({context.geo.normalized_name}), but response cites Telangana state regulations.",
                        suggested_correction="Cite Tamil Nadu Shops and Establishments Act and local municipal corporations.",
                    ))

        # -------------------------------------------------------------
        # 2. Business Model & Sector Consistency Check
        # -------------------------------------------------------------
        # Skincare / Cosmetics should NOT have FSSAI
        if context.sector == "beauty_wellness" or context.subtype == "skincare_d2c":
            if "fssai" in text_lower or "food safety" in text_lower:
                findings.append(CriticFinding(
                    dimension="business_model",
                    severity="ERROR",
                    issue="Food Regulatory Leakage into Skincare",
                    detail="FSSAI is a food safety authority and does not regulate cosmetics or skincare products.",
                    suggested_correction="Cite Central Drugs Standard Control Organisation (CDSCO) / Drugs and Cosmetics Act, 1940.",
                ))

        # Traditional Tea Stall should NOT have ₹1.5L/mo cloud kitchen model
        if context.subtype == "tea_stall" and context.budget_inr and context.budget_inr < 150000:
            if "cloud kitchen" in text_lower and "not feasible as a cloud kitchen" in text_lower:
                findings.append(CriticFinding(
                    dimension="business_model",
                    severity="WARNING",
                    issue="Irrelevant Cloud Kitchen Framing",
                    detail="Tea stall was unnecessarily framed as an unviable cloud kitchen rather than directly evaluating stall economics.",
                    suggested_correction="Evaluate street stall or kiosk unit economics directly.",
                ))

        # -------------------------------------------------------------
        # 3. Evidence Applicability Check
        # -------------------------------------------------------------
        if applicability and applicability.rejected_evidence:
            for rejected_ev, reasons in applicability.rejected_evidence:
                doc_title = (rejected_ev.title or "").lower()
                # Check if rejected doc was erroneously cited as a fact
                if doc_title and doc_title in text_lower:
                    findings.append(CriticFinding(
                        dimension="evidence_integrity",
                        severity="ERROR",
                        issue="Rejected Evidence Cited as Grounding",
                        detail=f"Response relies on document '{rejected_ev.title}' which was rejected: {'; '.join(reasons)}",
                        suggested_correction="Remove citations to rejected document and label claim as planning assumption.",
                    ))

        # -------------------------------------------------------------
        # 4. Scoped Invariant Validation by Deliverable Type (Phase 06.3.8)
        # -------------------------------------------------------------
        delivs = deliverables or []

        # DEF-009: `analysis` is the name of the graph node every request passes
        # through — not a financial deliverable. Having it here made `is_financial`
        # true for every turn, so the invariant scanner ran on conversational prose
        # and blocked it. A question is not a budget submission.
        FINANCIAL_TASK_TYPES = frozenset({
            "finance", "cost_model", "funding_plan", "budget", "financial_model",
        })

        is_financial = (
            authoritative_plan is not None
            or any(d in ("cost_model", "funding_plan") for d in delivs)
            or task_type in FINANCIAL_TASK_TYPES
            or (
                total_budget is not None
                and any(kw in (goal or "").lower() for kw in (
                    "budget", "capex", "startup capital", "cost model",
                    "unit economics", "runway", "break-even", "cash flow",
                    "break even"))
            )
        )

        fin_report: FinancialValidationReport | None = None
        if is_financial:
            fin_report = FinancialInvariantValidator.scan_text_and_tables(
                text,
                total_budget=total_budget or (float(context.budget_inr) if context.budget_inr else None),
                authoritative_plan=authoritative_plan,
            )

            # A budget in the request is a parameter, not a plan. Only the deterministic
            # engine (or an explicit structured allocation table with contradictions)
            # produces line items that can be allocation-validated; conversational prose cannot.
            has_table = bool(re.search(r"^\|.*\|.*\|", text, re.M))
            has_plan = authoritative_plan is not None

            for v in fin_report.violations:
                is_table_contradiction = (
                    has_table
                    and total_budget is not None
                    and v.rule_id in (
                        "BUDGET_OVERALLOCATION",
                        "UNALLOCATED_BUDGET_GAP",
                        "STATED_TOTAL_DISCREPANCY",
                        "NEGATIVE_BUDGET_VALUE",
                    )
                )
                severity = v.severity.value if (has_plan or is_table_contradiction) else "WARNING"
                findings.append(CriticFinding(
                    dimension="financial",
                    severity=severity,
                    issue=v.rule_id,
                    detail=v.description,
                    suggested_correction=(
                        "Reconcile working capital reserve with monthly burn or align "
                        "revenue with stated daily ticket volume."
                    ),
                ))

        # Determine verdict
        has_errors = any(f.severity == "ERROR" for f in findings)
        has_warnings = any(f.severity == "WARNING" for f in findings)

        if has_errors:
            verdict = CriticVerdict.BLOCK
            passed = False
            summary = f"Critic blocked response: {len([f for f in findings if f.severity == 'ERROR'])} critical violation(s) detected."
        elif has_warnings:
            verdict = CriticVerdict.WARNING
            passed = True
            summary = f"Critic approved with {len(findings)} advisory warning(s)."
        else:
            verdict = CriticVerdict.PASS
            passed = True
            summary = "All geographic, business sector, evidence applicability, and financial invariant checks passed."

        return CriticEvaluation(
            verdict=verdict,
            passed=passed,
            findings=findings,
            financial_report=fin_report,
            summary_rationale=summary,
        )

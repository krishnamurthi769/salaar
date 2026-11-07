"""SALAAR Evidence Applicability Engine.

Evaluates candidate retrieved documents and statutory records against structured business context.
Ensures that retrieval availability is never mistaken for evidence relevance.
Supports fragment-level evaluation for mixed-relevance documents.
"""
from __future__ import annotations

import copy
import dataclasses
import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Sequence

from apps.knowledge.retrieval import Evidence
from apps.pipeline.business_context import BusinessContext

logger = logging.getLogger("salaar.applicability")


class ApplicabilityStatus(str, Enum):
    APPLICABLE = "APPLICABLE"
    PARTIALLY_APPLICABLE = "PARTIALLY_APPLICABLE"
    IRRELEVANT = "IRRELEVANT"
    OUTDATED = "OUTDATED"


class ClaimType(str, Enum):
    VERIFIED_FACT = "VERIFIED_FACT"
    CALCULATED_RESULT = "CALCULATED_RESULT"
    PLANNING_ASSUMPTION = "PLANNING_ASSUMPTION"
    UNKNOWN_UNPROVEN = "UNKNOWN_UNPROVEN"


@dataclass
class EvidenceEvaluation:
    evidence: Evidence
    status: ApplicabilityStatus
    claim_type: ClaimType
    rejection_reasons: list[str] = field(default_factory=list)
    applicable_fragments: list[str] = field(default_factory=list)
    rejected_fragments: list[tuple[str, list[str]]] = field(default_factory=list)
    filtered_evidence: Evidence | None = None
    applicability_notes: str = ""


@dataclass
class ApplicabilityAssessment:
    business_context: BusinessContext
    evaluations: list[EvidenceEvaluation]
    applicable_evidence: list[Evidence]
    partially_applicable_evidence: list[Evidence]
    rejected_evidence: list[tuple[Evidence, list[str]]]
    guidance_for_reasoning: str


def evaluate_evidence_applicability(
    evidence_list: Sequence[Evidence],
    context: BusinessContext,
) -> ApplicabilityAssessment:
    """Evaluate candidate evidence against the structured business context at document and fragment levels."""
    evaluations: list[EvidenceEvaluation] = []
    applicable: list[Evidence] = []
    partially_applicable: list[Evidence] = []
    rejected: list[tuple[Evidence, list[str]]] = []

    biz_sector = context.sector
    biz_subtype = context.subtype
    biz_city = ((context.geo.normalized_name or "") if context.geo else "").lower()
    biz_state = ((context.geo.state_or_region or "") if context.geo else "").lower()
    biz_budget = context.budget_inr

    for ev in evidence_list:
        raw_text = ev.text or ""
        paragraphs = [p.strip() for p in raw_text.split("\n\n") if p.strip()]
        if not paragraphs:
            paragraphs = [p.strip() for p in raw_text.split("\n") if p.strip()]
        if not paragraphs:
            paragraphs = [raw_text.strip()]

        app_frags: list[str] = []
        rej_frags: list[tuple[str, list[str]]] = []

        for p in paragraphs:
            p_lower = p.lower()
            p_reasons: list[str] = []

            # 1. Statutory / Regulatory Check
            is_fssai = "fssai" in p_lower or "food safety" in p_lower
            if is_fssai and biz_sector != "food_beverage":
                p_reasons.append(f"FSSAI food regulatory record is inapplicable to non-food sector: {biz_sector}")

            # 2. Municipal / Local Jurisdiction Check
            if ("ghmc" in p_lower or "greater hyderabad" in p_lower) and "hyderabad" not in biz_city:
                target_loc = context.geo.normalized_name if context.geo else "target location"
                p_reasons.append(f"GHMC municipal trade license applies only to Hyderabad, not to {target_loc}")

            for city_token in ["hyderabad", "bengaluru", "kochi", "mumbai", "delhi", "chennai", "tiruppur", "patna"]:
                if city_token in p_lower and city_token != biz_city:
                    # Check if paragraph makes local specific claims
                    if any(kw in p_lower for kw in ("rent", "commercial lease", "municipal", "catchment", "market rate", "sq.ft.", "bbmp", "wholesaler", "wholesalers", "credit terms", "local market", "street")):
                        p_reasons.append(f"Local {city_token.title()} market/municipal metric is inapplicable to {biz_city.title() or 'target location'}")

            # 3. State Jurisdiction Check
            for st_token in ["telangana", "kerala", "tamil nadu", "bihar", "karnataka", "maharashtra", "gujarat"]:
                if st_token in p_lower and st_token != biz_state:
                    if any(kw in p_lower for kw in ("shops act", "municipal", "discom", "power board", "state tax", "tsbpass", "ts-bpass")):
                        p_reasons.append(f"{st_token.title()} state statutory body is inapplicable to {biz_state.title() or 'target state'}")

            # 4. Sector & Subtype Check
            is_cloud_kitchen = "cloud kitchen" in p_lower or "ghost kitchen" in p_lower or "swiggy/zomato unit economics" in p_lower
            if is_cloud_kitchen and biz_subtype != "cloud_kitchen":
                p_reasons.append(f"Cloud kitchen unit economics model does not apply to {biz_subtype} ({biz_sector})")

            # Check kitchen equipment for non-food businesses
            if any(kw in p_lower for kw in ("kitchen", "grease trap", "exhaust duct", "commercial range", "cooking")) and biz_sector != "food_beverage":
                p_reasons.append(f"Commercial kitchen equipment metric is inapplicable to non-food sector: {biz_sector}")

            # 5. Financial Scale Check
            if ("₹1,50,000/month" in p_lower or "60,000 rent" in p_lower or "₹1,50,000" in p_lower) and "kitchen" in p_lower:
                if biz_budget is not None and biz_budget < 200000:
                    p_reasons.append(f"Large commercial kitchen OpEx (₹1.5L/mo) cannot apply to micro-budget business (₹{biz_budget:,})")

            # 6. Outdated Fee Schedule & Repealed Rates Check
            if any(kw in p_lower for kw in ("outdated fee schedule", "superseded fee", "prior to 2020 fee", "outdated 2018 schedule", "repealed fee structure", "obsolete municipal tariff")):
                p_reasons.append("Outdated fee schedule: regulatory rates are superseded by current notified tariffs.")

            if p_reasons:
                rej_frags.append((p, p_reasons))
            else:
                app_frags.append(p)

        # Classify the evidence based on fragment-level outcomes
        all_reasons = [r for _, r_list in rej_frags for r in r_list]

        if not app_frags:
            # Whole document rejected
            status = ApplicabilityStatus.IRRELEVANT
            claim_type = ClaimType.UNKNOWN_UNPROVEN
            filtered_ev = None
            rejected.append((ev, all_reasons))
            logger.info("evidence rejected by applicability engine", extra={
                "event": "evidence_rejected",
                "doc_title": ev.title,
                "reasons": all_reasons,
                "sector": biz_sector,
            })
        elif not rej_frags:
            # Whole document applicable
            status = ApplicabilityStatus.APPLICABLE
            claim_type = ClaimType.VERIFIED_FACT
            filtered_ev = ev
            applicable.append(ev)
        else:
            # Partially applicable (mixed document): filter out inapplicable fragments
            status = ApplicabilityStatus.PARTIALLY_APPLICABLE
            claim_type = ClaimType.PLANNING_ASSUMPTION
            sanitized_text = "\n\n".join(app_frags)
            filtered_ev = dataclasses.replace(ev, text=sanitized_text)
            partially_applicable.append(filtered_ev)
            logger.info("evidence partially filtered by applicability engine", extra={
                "event": "evidence_partially_applicable",
                "doc_title": ev.title,
                "kept_fragments": len(app_frags),
                "rejected_fragments": len(rej_frags),
                "reasons": all_reasons,
            })

        evaluation = EvidenceEvaluation(
            evidence=ev,
            status=status,
            claim_type=claim_type,
            rejection_reasons=all_reasons,
            applicable_fragments=app_frags,
            rejected_fragments=rej_frags,
            filtered_evidence=filtered_ev,
            applicability_notes="; ".join(all_reasons) if all_reasons else "Applicable to business context.",
        )
        evaluations.append(evaluation)

    # Formulate explicit guidance for Sarvam-105B reasoning
    guidance_lines = [
        f"OPERATING CONTEXT: {context.subtype.upper()} in {context.geo.normalized_name if context.geo else 'NATIONAL/ONLINE'}",
        f"SECTOR: {context.sector} | MODEL: {context.operating_model}",
    ]
    if context.budget_inr:
        guidance_lines.append(f"TOTAL CAPITAL: ₹{context.budget_inr:,}")

    if not applicable and not partially_applicable:
        guidance_lines.append(
            "EVIDENCE STATUS: No domain-specific benchmark files exist in the knowledge base for this sector/city. "
            "DO NOT HALLUCINATE OR SUBSTITUTE UNRELATED CLOUD KITCHEN METRICS. "
            "Clearly state: 'I can provide a strategic planning framework, but local cost and regulatory figures require market validation.'"
        )
    else:
        guidance_lines.append(
            f"EVIDENCE STATUS: {len(applicable)} source(s) verified as directly applicable; "
            f"{len(partially_applicable)} source(s) partially transferable. "
            f"Strictly exclude all {len(rejected)} rejected document(s)."
        )

    return ApplicabilityAssessment(
        business_context=context,
        evaluations=evaluations,
        applicable_evidence=applicable,
        partially_applicable_evidence=partially_applicable,
        rejected_evidence=rejected,
        guidance_for_reasoning="\n".join(guidance_lines),
    )

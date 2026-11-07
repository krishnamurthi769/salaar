"""Tests for Module 01: Statutory Knowledge & Regulatory Grounding Integrity.

Validates:
1. Revised FSSAI 2026 thresholds (Registration <= ₹1.5 Cr, State License <= ₹50 Cr).
2. Outdated ₹12 Lakh threshold detection and deprecation.
3. Explicit verification warning on unsupported Telangana LPG manifold claims.
4. Separation of statutory text from AI interpretation.
"""
from __future__ import annotations

import pytest

from apps.knowledge.statutory import (
    STATUTORY_REGISTRY,
    StatutoryAuthority,
    audit_statutory_text,
)


def test_fssai_revised_2026_thresholds():
    fssai = STATUTORY_REGISTRY.get("FSSAI_REGISTRATION")
    assert fssai is not None
    assert fssai.human_verification_status == "VERIFIED_STATUTE"
    assert "₹1.5 Crore" in fssai.applicable_conditions
    assert "₹50 Crore" in fssai.applicable_conditions
    assert fssai.effective_date == "2026-04-01"
    assert "69c6a23234827order_27032026.pdf" in fssai.official_source_url


def test_outdated_fssai_threshold_detection():
    # If text references the obsolete 12 lakh threshold, test that registry flags it as superseded
    text = "FSSAI registration is required only if turnover is less than 12 lakh rupees per year."
    audits = audit_statutory_text(text)
    fssai_audit = next((a for a in audits if a.detected_topic == "FSSAI_REGISTRATION"), None)
    assert fssai_audit is not None
    assert "superseded" in fssai_audit.applicable_conditions
    assert "₹1.5 Crore" in fssai_audit.applicable_conditions


def test_telangana_fire_noc_unsupported_lpg_claim_has_warning():
    fire = STATUTORY_REGISTRY.get("TELANGANA_FIRE_NOC")
    assert fire is not None
    assert fire.human_verification_status == "NEEDS_HUMAN_REVIEW"
    assert fire.verification_warning is not None
    assert "Do not treat 100 kg cylinder claims as gazetted law" in fire.verification_warning

    text = "You need a Fire NOC because commercial kitchens with LPG manifold need clearance."
    audits = audit_statutory_text(text)
    fire_audit = next((a for a in audits if a.detected_topic == "TELANGANA_FIRE_NOC"), None)
    assert fire_audit is not None
    assert fire_audit.is_statute_verified is False
    assert "verification warnings" in fire_audit.disclaimer


def test_separation_of_statutory_text_and_ai_interpretation():
    for key, record in STATUTORY_REGISTRY.items():
        assert len(record.statutory_text) > 20
        assert len(record.ai_interpretation) > 20
        assert record.official_source_url.startswith("https://")
        assert record.effective_date != ""

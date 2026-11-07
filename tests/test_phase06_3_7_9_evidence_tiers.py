"""SALAAR Phase 06.3.7.9 — Evidence Tier Taxonomy, Type-Level Enforcement & Verified Market Data Suite.

Covers:
Task 1:
1. A plan containing all four tiers renders each correctly.
2. tier=verified without source_url raises a validation error.
3. A calculated value with an assumption input is itself marked "calculated from assumption" — taint propagates.
4. No numeric field can be constructed without a tier (type-level test).
5. PlanLineItem Django model validation rejects tier=verified without source_name, source_url, and as_of date.
6. Plan summary computes exact count: "X of Y figures are verified; Z are assumptions you should check."

Task 2:
7. Hyderabad verified market rates dataset contains >= 15 real, checkable values with source_name, source_url, as_of date.
8. Hyderabad cloud kitchen plan generates verified figures from seeded rates.
9. Non-Hyderabad plans maintain unverified local inputs strictly as tier=ASSUMPTION (no false generalization).
10. Dynamic disclaimer renders the computed count instead of static text.
"""
from __future__ import annotations

import datetime
from decimal import Decimal
import pytest
from django.core.exceptions import ValidationError

from apps.missions.evidence import (
    EvidenceTier,
    TierValidationError,
    TieredNumber,
    compute_plan_evidence_summary,
)
from apps.missions.models import PlanLineItem, Mission
from apps.missions.market_data import HYDERABAD_VERIFIED_RATES
from apps.missions.engine import generate_business_blueprint, synthesize_business_launch_model
from apps.pipeline.business_context import extract_business_context


# ===========================================================================
# 1. TYPE-LEVEL ENFORCEMENT TESTS (TASK 1)
# ===========================================================================
def test_no_numeric_field_can_be_constructed_without_a_tier():
    """Type-level test: Proves no numeric figure can exist without an explicit EvidenceTier."""
    with pytest.raises(TypeError):
        TieredNumber(1000)  # type: ignore

    with pytest.raises(TierValidationError) as exc_none:
        TieredNumber(1000, None)  # type: ignore
    assert "every numeric value" in str(exc_none.value).lower()

    with pytest.raises(TierValidationError) as exc_invalid:
        TieredNumber(1000, "estimated")  # type: ignore
    assert "invalid evidence tier" in str(exc_invalid.value).lower()

    with pytest.raises(TierValidationError):
        TieredNumber(1000, 42)  # type: ignore


# ===========================================================================
# 2. VALIDATION OF TIER=VERIFIED REQUIREMENTS (TASK 1)
# ===========================================================================
def test_tier_verified_without_source_url_raises_validation_error():
    """tier=verified strictly requires source_name, source_url, and as_of date."""
    valid_date = datetime.date(2026, 3, 15)

    with pytest.raises(TierValidationError) as exc:
        TieredNumber(
            50000,
            EvidenceTier.VERIFIED,
            source_name="Telangana Electricity Regulatory Commission",
            source_url="",
            as_of=valid_date,
        )
    assert "source_url" in str(exc.value)

    with pytest.raises(TierValidationError) as exc_name:
        TieredNumber(
            50000,
            EvidenceTier.VERIFIED,
            source_name=None,
            source_url="https://tserc.gov.in",
            as_of=valid_date,
        )
    assert "source_name" in str(exc_name.value)

    with pytest.raises(TierValidationError) as exc_date:
        TieredNumber(
            50000,
            EvidenceTier.VERIFIED,
            source_name="TSERC",
            source_url="https://tserc.gov.in",
            as_of=None,
        )
    assert "as_of" in str(exc_date.value)


@pytest.mark.django_db
def test_django_model_tier_verified_validation():
    """PlanLineItem model full_clean() rejects tier=verified without all 3 fields."""
    item_no_url = PlanLineItem(
        name="Commercial Rent",
        amount=Decimal("18000.00"),
        evidence_tier=EvidenceTier.VERIFIED.value,
        source_name="MagicBricks Commercial Kondapur",
        as_of=datetime.date(2026, 1, 1),
    )
    with pytest.raises(ValidationError) as exc:
        item_no_url.full_clean()
    assert "source_url" in exc.value.message_dict

    item_valid = PlanLineItem(
        name="Commercial Rent",
        amount=Decimal("18000.00"),
        evidence_tier=EvidenceTier.VERIFIED.value,
        source_name="Registration & Stamps Department, Government of Telangana",
        source_url="https://registration.telangana.gov.in/",
        as_of=datetime.date(2026, 1, 15),
    )
    item_valid.full_clean()
    item_valid.save()
    assert item_valid.pk is not None


# ===========================================================================
# 3. TAINT PROPAGATION TESTS (TASK 1)
# ===========================================================================
def test_calculated_value_with_assumption_input_taints_to_calculated_from_assumption():
    """A calculated value with an assumption input is marked 'calculated from assumption'."""
    verified_rent = TieredNumber(
        18000,
        EvidenceTier.VERIFIED,
        source_name="99acres Kondapur Commercial Index",
        source_url="https://www.99acres.com/rent-in-kondapur-hyderabad",
        as_of=datetime.date(2026, 2, 1),
    )
    assumption_staff = TieredNumber(
        22000,
        EvidenceTier.ASSUMPTION,
        label="Head cook monthly wage estimate",
    )

    calc_burn = TieredNumber.calculate(
        value=verified_rent.value + assumption_staff.value,
        formula="rent + staff",
        inputs=[verified_rent, assumption_staff],
        label="Monthly OpEx Burn",
    )

    assert calc_burn.tier == EvidenceTier.CALCULATED
    assert calc_burn.is_tainted_by_assumption is True
    assert calc_burn.taint_status == "calculated from assumption"
    assert calc_burn.tier_label == "calculated from assumption"
    assert calc_burn.formula == "rent + staff"
    assert len(calc_burn.inputs) == 2
    assert "[CALCULATED: assumption]" in calc_burn.render()


def test_deep_taint_propagation_chain():
    """Taint propagates through multiple calculation layers."""
    base_assumption = TieredNumber(10000, EvidenceTier.ASSUMPTION)
    first_calc = TieredNumber.calculate(20000, "2 * base", [base_assumption])
    second_calc = TieredNumber.calculate(40000, "2 * first", [first_calc])

    assert first_calc.is_tainted_by_assumption is True
    assert second_calc.is_tainted_by_assumption is True
    assert second_calc.taint_status == "calculated from assumption"


def test_pure_verified_calculated_value_is_not_tainted():
    """A calculated value whose inputs are ALL verified is NOT tainted."""
    v1 = TieredNumber(
        10000,
        EvidenceTier.VERIFIED,
        source_name="Source A",
        source_url="https://a.gov.in",
        as_of=datetime.date(2026, 1, 1),
    )
    v2 = TieredNumber(
        20000,
        EvidenceTier.VERIFIED,
        source_name="Source B",
        source_url="https://b.gov.in",
        as_of=datetime.date(2026, 1, 1),
    )
    calc_pure = TieredNumber.calculate(30000, "v1 + v2", [v1, v2])

    assert calc_pure.is_tainted_by_assumption is False
    assert calc_pure.taint_status == "calculated from verified"
    assert calc_pure.marker() == "[CALCULATED]"


# ===========================================================================
# 4. FOUR-TIER PLAN RENDERING TESTS (TASK 1)
# ===========================================================================
def test_plan_containing_all_four_tiers_renders_each_correctly():
    """A plan containing all four tiers renders each correctly in tables and text."""
    v = TieredNumber(
        250000,
        EvidenceTier.VERIFIED,
        source_name="NRAI Equipment Procurement Benchmark",
        source_url="https://nrai.org/benchmarks",
        as_of=datetime.date(2026, 1, 15),
    )
    a = TieredNumber(150000, EvidenceTier.ASSUMPTION)
    u = TieredNumber(10000, EvidenceTier.UNKNOWN)
    c = TieredNumber.calculate(
        value=v.value + a.value + u.value,
        formula="v + a + u",
        inputs=[v, a, u],
    )

    rendered_v = v.render()
    rendered_a = a.render()
    rendered_u = u.render()
    rendered_c = c.render()

    assert "[VERIFIED]" in rendered_v
    assert "₹250,000" in rendered_v

    assert "[ASSUMPTION]" in rendered_a
    assert "₹150,000" in rendered_a

    assert "[UNKNOWN]" in rendered_u
    assert "₹10,000" in rendered_u

    assert "[CALCULATED: assumption]" in rendered_c
    assert "₹410,000" in rendered_c


# ===========================================================================
# 5. DYNAMIC EVIDENCE SUMMARY COMPUTATION TESTS (TASK 1)
# ===========================================================================
def test_plan_summary_computes_exact_count():
    """The plan summary must state a count: 'X of Y figures are verified; Z are assumptions you should check.'"""
    figs = [
        TieredNumber(50000, EvidenceTier.VERIFIED, source_name="S1", source_url="https://s1.gov", as_of="2026-01-01"),
        TieredNumber(30000, EvidenceTier.VERIFIED, source_name="S2", source_url="https://s2.gov", as_of="2026-01-01"),
        TieredNumber(20000, EvidenceTier.ASSUMPTION),
        TieredNumber(15000, EvidenceTier.ASSUMPTION),
        TieredNumber(10000, EvidenceTier.ASSUMPTION),
    ]
    summary = compute_plan_evidence_summary(figs)

    assert summary["total_count"] == 5
    assert summary["verified_count"] == 2
    assert summary["assumption_count"] == 3
    assert summary["summary_text"] == "2 of 5 figures are verified; 3 are assumptions you should check."


# ===========================================================================
# 6. SEEDED HYDERABAD VERIFIED MARKET DATA TESTS (TASK 2)
# ===========================================================================
def test_hyderabad_market_rates_dataset_size_and_fields():
    """Task 2(a, b): Verified rates for Hyderabad must have >=15 values, each with source_name, source_url, as_of."""
    rates = HYDERABAD_VERIFIED_RATES
    assert len(rates) >= 15, f"Expected >= 15 verified Hyderabad rates, found {len(rates)}"

    for key, rate in rates.items():
        assert rate.city == "Hyderabad"
        assert rate.rate_value > 0
        assert rate.evidence_tier == EvidenceTier.VERIFIED
        assert bool(rate.source_name and rate.source_name.strip()), f"Rate {key} missing source_name"
        assert bool(rate.source_url and rate.source_url.startswith("http")), f"Rate {key} has invalid source_url: {rate.source_url}"
        assert isinstance(rate.as_of, datetime.date), f"Rate {key} missing valid as_of date"

        # Verify rate can be converted to TieredNumber without validation errors
        tn = rate.to_tiered_number()
        assert tn.tier == EvidenceTier.VERIFIED
        assert "[VERIFIED]" in tn.render()


def test_hyderabad_cloud_kitchen_plan_generates_verified_figures():
    """Task 2(c): Hyderabad cloud kitchen plan contains verified figures from real market inputs."""
    m = Mission(
        title="Cloud Kitchen",
        objective="I want to open a cloud kitchen in Hyderabad with a ₹5 lakh budget.",
        location="Hyderabad",
    )
    bp = generate_business_blueprint(m)

    assert "[VERIFIED]" in bp
    assert "[ASSUMPTION]" in bp
    assert "[CALCULATED" in bp

    # Verify that the computed summary disclaimer is present
    assert "*All invariants verify internal mathematical consistency." in bp
    assert "figures are verified;" in bp
    assert "assumptions you should check" in bp


def test_non_hyderabad_plan_maintains_unverified_inputs_as_assumptions():
    """Task 2(b): Unverified figures in non-seeded cities remain tier=ASSUMPTION without inventing sources."""
    m = Mission(
        title="Tea Stall",
        objective="I want to start a tea stall in Warangal with a ₹80,000 budget.",
        location="Warangal",
    )
    bp = generate_business_blueprint(m)

    # In Warangal, local setup figures must NOT be falsely marked [VERIFIED]
    assert "[VERIFIED]" not in bp
    assert "[ASSUMPTION]" in bp
    assert "0 of 6 figures are verified; 1 calculated; 5 are assumptions you should check." in bp


def test_disclaimer_replaces_static_text_with_computed_count():
    """Task 2(d): Disclaimer states computed count instead of generic 'market input values are planning assumptions'."""
    ctx = extract_business_context("Bakery in Thrissur with 7 lakh budget")
    model = synthesize_business_launch_model(ctx)
    bp = model["blueprint_markdown"]

    assert "market input values (rents, equipment costs, wages) are planning assumptions" not in bp
    assert "*All invariants verify internal mathematical consistency." in bp
    assert model["evidence_summary"]["summary_text"] in bp

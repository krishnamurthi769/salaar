"""SALAAR Structured Business Context Extractor.

Extracts semantic sector, subtype, operating model, physical vs digital classification,
and target customer geography from natural language founder queries.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from apps.pipeline.geo import extract_location, GeographicEntity

OperatingModel = Literal["physical_store", "delivery_only", "digital_remote", "manufacturing_b2b", "hybrid"]

# Sector & Subtype Definitions
SECTOR_TAXONOMY: list[tuple[str, str, re.Pattern[str], OperatingModel]] = [
    # Food & Beverage
    ("food_beverage", "tea_stall", re.compile(r"(?i)\b(tea\s*stall|chai\s*stall|tea\s*point|tea\s*shop|chai\s*tapri)\b"), "physical_store"),
    ("food_beverage", "cloud_kitchen", re.compile(r"(?i)\b(cloud\s*kitchen|ghost\s*kitchen|dark\s*kitchen|virtual\s*kitchen|food\s*delivery)\b"), "delivery_only"),
    ("food_beverage", "bakery", re.compile(r"(?i)\b(bakery|bakehouse|cake\s*shop|pastry\s*shop)\b"), "physical_store"),
    ("food_beverage", "restaurant_cafe", re.compile(r"(?i)\b(restaurant|cafe|dhaba|bistro|eatery|tiffin\s*centre)\b"), "physical_store"),

    # Textile & Apparel
    ("textile_apparel", "tailoring_unit", re.compile(r"(?i)\b(tailor|tailoring|garment\s*unit|stitching|apparel\s*manufacturing)\b"), "manufacturing_b2b"),
    ("textile_apparel", "saree_shop", re.compile(r"(?i)\b(saree\s*shop|saree\s*store|silk\s*store|textile\s*retail)\b"), "physical_store"),
    ("textile_apparel", "boutique", re.compile(r"(?i)\b(boutique|fashion\s*studio|clothing\s*brand)\b"), "hybrid"),

    # Beauty, Wellness & Personal Care
    ("beauty_wellness", "skincare_d2c", re.compile(r"(?i)\b(skincare|cosmetics|d2c\s*brand|personal\s*care|beauty\s*brand)\b"), "digital_remote"),
    ("beauty_wellness", "salon_spa", re.compile(r"(?i)\b(salon|beauty\s*parlour|spa|barber)\b"), "physical_store"),

    # Education & Knowledge
    ("education", "tuition_centre", re.compile(r"(?i)\b(tuition|coaching|classes|study\s*centre|tutorial)\b"), "physical_store"),
    ("education", "edtech", re.compile(r"(?i)\b(edtech|online\s*course|learning\s*platform)\b"), "digital_remote"),

    # Automotive & Mobility
    ("automotive", "bike_garage", re.compile(r"(?i)\b(bike\s*service|bike\s*garage|two\s*wheeler|motorcycle\s*workshop|auto\s*garage)\b"), "physical_store"),
    ("automotive", "ev_charging", re.compile(r"(?i)\b(ev\s*charging|battery\s*swap)\b"), "physical_store"),

    # Consumer Tech & Electronics Repair
    ("consumer_electronics", "mobile_repair_kiosk", re.compile(r"(?i)\b(mobile\s*repair|phone\s*repair|repair\s*kiosk|device\s*service)\b"), "physical_store"),

    # Digital & Professional Services
    ("technology_services", "digital_agency", re.compile(r"(?i)\b(freelancer\s*to\s*agency|freelanc|digital\s*agency|marketing\s*agency|design\s*agency|web\s*agency|it\s*services)\b"), "digital_remote"),
    ("technology_services", "saas_software", re.compile(r"(?i)\b(saas|software|mobile\s*app|web\s*platform|ai\s*tool|b2b\s*software)\b"), "digital_remote"),

    # Agriculture & Processing
    ("agriculture", "farming_processing", re.compile(r"(?i)\b(dairy|poultry|hydroponic(?:s)?|organic\s*farming|food\s*processing|agro|milling)\b"), "manufacturing_b2b"),

    # Logistics & Warehousing
    ("logistics", "hyperlocal_delivery", re.compile(r"(?i)\b(delivery\s*fleet|3pl|courier|warehousing|cold\s*storage)\b"), "hybrid"),
]


@dataclass
class BusinessContext:
    raw_query: str
    sector: str
    subtype: str
    operating_model: OperatingModel
    is_digital_remote: bool
    requires_physical_locality: bool
    geo: GeographicEntity | None
    budget_inr: int | None
    horizon_days: int
    confidence: float
    unconfirmed_fields: list[str] = field(default_factory=list)


def extract_business_context(
    query: str,
    *,
    budget: int | None = None,
    horizon_days: int = 90,
    prior_location: str | None = None,
) -> BusinessContext:
    """Analyze query and extract unified business context, sector, model, and geography."""
    cleaned = (query or "").strip()
    lowered = cleaned.lower()

    matched_sector = "general_business"
    matched_subtype = "general_venture"
    matched_model: OperatingModel = "physical_store"
    confidence = 0.60

    for sector, subtype, pattern, model in SECTOR_TAXONOMY:
        if pattern.search(lowered):
            matched_sector = sector
            matched_subtype = subtype
            matched_model = model
            confidence = 0.90
            break

    # Determine digital/remote vs physical
    is_digital = matched_model == "digital_remote" or any(
        kw in lowered for kw in ("online", "remote", "d2c", "agency", "freelanc", "saas", "software", "digital")
    )

    requires_physical_locality = (not is_digital) and matched_model in ("physical_store", "delivery_only")

    # Extract location
    geo = extract_location(cleaned)
    if geo is None and prior_location:
        geo = extract_location(prior_location)

    # Extract budget if not provided
    if budget is None:
        from apps.pipeline.intent import parse_budget
        budget = parse_budget(cleaned)

    unconfirmed: list[str] = []
    if budget is None:
        unconfirmed.append("budget")
    if requires_physical_locality and geo is None:
        unconfirmed.append("location")

    return BusinessContext(
        raw_query=cleaned,
        sector=matched_sector,
        subtype=matched_subtype,
        operating_model=matched_model,
        is_digital_remote=is_digital,
        requires_physical_locality=requires_physical_locality,
        geo=geo,
        budget_inr=budget,
        horizon_days=horizon_days,
        confidence=confidence,
        unconfirmed_fields=unconfirmed,
    )

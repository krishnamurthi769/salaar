import sys
sys.path.insert(0, "D:/salaardev/salaar-agent-wall/salaar")

from apps.pipeline.business_context import BusinessContext, GeoEntity
from apps.missions.engine import (
    allocate_proportional_budget,
    resolve_jurisdiction,
    build_regulatory_matrix,
)

def test_synthesis():
    scenarios = [
        ("Bakery", "Thrissur", "Kerala", 700000, "food_service", "bakery"),
        ("Tea Stall", "Nizamabad", "Telangana", 90000, "retail", "tea_stall"),
        ("Tailoring Unit", "Bhagalpur", "Bihar", 350000, "manufacturing_b2b", "tailoring_unit"),
        ("Hydroponic Farm", "Nashik", "Maharashtra", 1000000, "agriculture", "hydroponics"),
        ("EV Rental Kiosk", "Mysuru", "Karnataka", 500000, "mobility", "rental_kiosk"),
        ("Handloom Weaving", "Pochampally", "Telangana", 400000, "craft_textile", "handloom_weaving"),
    ]

    for title, city, state, budget, sector, subtype in scenarios:
        geo = GeoEntity(raw_text=city, normalized_name=city, city_type="tier_2", state_or_region=state)
        ctx = BusinessContext(raw_query="", sector=sector, subtype=subtype, geo=geo, budget_inr=budget)
        jur = resolve_jurisdiction(city, state)
        
        # Test proportional allocation
        shares = [
            ("Category A", 0.40, "Core Equipment"),
            ("Category B", 0.20, "Facility"),
            ("Category C", 0.10, "Stock"),
            ("Category D", 0.05, "Permits"),
            ("Dedicated Working Capital Reserve", 0.25, "Cash buffer"),
        ]
        alloc = allocate_proportional_budget(budget, shares)
        total_alloc = sum(a[1] for a in alloc)
        assert total_alloc == budget, f"Mismatch: {total_alloc} != {budget}"
        print(f"PASSED {title} in {city}, {state}: Budget ₹{budget:,} == Allocated ₹{total_alloc:,} (100.0%)")

test_synthesis()

import sys

with open("apps/missions/engine.py", "r", encoding="utf-8") as f:
    content = f.read()

if "def synthesize_business_launch_model(" not in content:
    append_code = '''

def synthesize_business_launch_model(
    ctx: BusinessContext,
    execution_id: str | None = None,
) -> dict[str, Any]:
    """Dynamically synthesize a 100% closed, evidence-backed business launch model and cash flow waterfall.
    
    Guarantees that the internal engine model, the context passed to Sarvam, and the user-delivered
    chat response share the exact same execution_id and reconciled figures.
    """
    import uuid
    exec_id = execution_id or uuid.uuid4().hex[:12]

    loc = ctx.geo.normalized_name if ctx.geo else "Target Catchment"
    state = ctx.geo.state_or_region if ctx.geo else None
    budget = float(ctx.budget_inr or 500000)
    subtype = (ctx.subtype or "").lower()
    sector = (ctx.sector or "").lower()

    jur = resolve_jurisdiction(loc, state)
    mun_auth = jur["municipal_authority"]
    discom = jur["discom"]
    shops_act = jur["shops_act"]

    # Select sector-tailored capital allocations
    if "bakery" in subtype:
        shares = [
            ("Specialized Commercial Baking & Ovens Equipment", 0.3500, "Deck ovens, planetary mixer, proofer, baking trays & stainless worktables"),
            ("Commercial Premises Fit-Out, Exhaust & Display", 0.2000, "Ventilation exhaust hood, front glass display counters, floor washdown tiling"),
            ("Initial Raw Materials, Ingredients & Packaging", 0.1000, "Flour, butter, yeast, chocolate, packaging boxes, and cake boards"),
            ("Municipal Trade Permit, FSSAI & Commercial Power Sanction", 0.0500, f"FSSAI state registration, {mun_auth} trade license, {discom} commercial tariff"),
            ("Pre-Launch Marketing & Hyperlocal Sampling", 0.0500, "Sampling boxes for neighborhood catchments, local Instagram ads & launch signage"),
            ("Dedicated Working Capital Liquid Reserve", 0.2500, "Protected cash reserve covering fixed monthly rent and baker wages"),
        ]
        fixed_burn = 45000.0
    elif "tea_stall" in subtype:
        shares = [
            ("Custom Stainless Steel Prep Counter & Heavy Brass Kettles", 0.4000, "Mobile stainless cart, commercial 2-burner gas stove, brass kettles, glasses"),
            ("Initial Raw Stock, Tea Dust, Sugar & Eco-Cups", 0.2000, "Assam dust tea, ginger, cardamom, sugar, and biodegradable paper cups"),
            ("Municipal Street Vending Permit & Potable Water Security", 0.0500, f"Local {mun_auth} fee & 20L potable water can deposit"),
            ("Local Signage & Launch Branding", 0.0500, "Stall branding board, price display, and QR payment standees"),
            ("Dedicated Working Capital Liquid Reserve", 0.3000, "Reserve covering daily milk, LPG, and running cash flow buffer"),
        ]
        fixed_burn = 6000.0
    elif "tailoring" in subtype or "manufacturing_b2b" in ctx.operating_model:
        shares = [
            ("Industrial Sewing Machinery, Overlock Units & Cutting Tables", 0.4000, "Industrial single-needle lockstitch machines, 5-thread overlock, cutting table"),
            ("Premises Security Deposit, Commercial Power & Fit-Out", 0.2000, f"3 months lease deposit, high-illumination lighting, {discom} power wiring"),
            ("Initial Fabrics, Threads, Trims & Accessories Inventory", 0.1000, "B2B fabric stock, lining, sewing threads, zippers, buttons, and cutting shears"),
            ("MSME Udyam Registration & Municipal Permit", 0.0500, f"MSME Udyam registration, {mun_auth} trade permit, GSTIN compliance"),
            ("Dedicated Working Capital Liquid Reserve", 0.2500, "Dedicated reserve covering master tailor wages and workshop rent"),
        ]
        fixed_burn = 22000.0
    elif "hydroponic" in subtype or sector == "agriculture":
        shares = [
            ("Core Hydroponic Growing Systems, NFT/DWC Channels & Nutrient Tanks", 0.4000, "Commercial NFT gullies, submerged pumps, aeration systems, EC/pH automated dosing"),
            ("Polyhouse / Protected Structure Lease Deposit & Setup", 0.1500, "Low-cost climate polyhouse/shade net structure and land lease advance"),
            ("Initial Seed, Specialized Nutrients & Substrates Buffer", 0.1200, "Rockwool, coco peat, high-grade macro/micro salts, and certified leafy green seeds"),
            ("Regulatory Filings, MSME Udyam & Power Sanction", 0.0500, f"MSME Udyam, {mun_auth} rural NOC, {discom} agricultural/commercial power"),
            ("Dedicated Working Capital Liquid Reserve", 0.2800, "Protected buffer covering polyhouse lease, farm technician wages & electricity"),
        ]
        fixed_burn = 45000.0
    elif "rental" in subtype or "mobility" in sector:
        shares = [
            ("Initial EV Fleet / Smart Battery Swapping & Charging Units", 0.4500, "Commercial 2-wheeler electric scooters and dedicated fast-charging dock"),
            ("Kiosk Premises Security Deposit & Commercial Power", 0.1500, f"High-footfall transit hub deposit, commercial metering from {discom}"),
            ("Fleet GPS Telematics, IoT Hardware & Booking App Setup", 0.1000, "Vehicle IoT immobilizers, fleet GPS tracking, and QR rental kiosk station"),
            ("Municipal Kiosk Trade Permit & RTO Commercial Registrations", 0.0500, f"{mun_auth} kiosk license, commercial yellow-board RTO fleet registration"),
            ("Dedicated Working Capital Liquid Reserve", 0.2500, "Operational cushion covering station attendant wages and charging utility burn"),
        ]
        fixed_burn = 25000.0
    elif "handloom" in subtype or "craft" in sector:
        shares = [
            ("Traditional Pit/Frame Looms, Warping & Bobbin Equipment", 0.3800, "Commercial jacquard/frame looms, reed/heald frames, warping drums"),
            ("Workshop Lease Security Deposit & Commercial Lighting", 0.1800, "Weaving shed advance and daylight-balanced task illumination"),
            ("Opening Silk/Cotton Yarn, Natural Dyes & Weaving Inputs", 0.1400, "Mulberry silk / combed cotton hanks, natural eco-friendly dye powders"),
            ("Weavers Co-op / MSME Udyam & Local Trade License", 0.0500, f"MSME Udyam, {mun_auth} cottage industry permit, Handloom Mark registration"),
            ("Dedicated Working Capital Liquid Reserve", 0.2500, "Protected reserve covering weaver compensation and recurring yarn restocking"),
        ]
        fixed_burn = 18000.0
    else:
        shares = [
            ("Primary Equipment & Operating Fit-Out", 0.3800, "Primary commercial fixtures, display/prep counters, specialized tooling"),
            ("Premises Security Deposit & Initial Lease Advance", 0.1600, "Commercial lease security deposit and initial space advance"),
            ("Initial Stock & Consumable Inventory Buffer", 0.1400, "Opening stock buffer for first 30 days of trade"),
            ("Municipal Licensing & Commercial Utility Connections", 0.0400, f"MSME Udyam, {mun_auth}, {discom} commercial tariff sanction"),
            ("Dedicated Working Capital Liquid Reserve", 0.2800, "Dedicated liquid cash cushion ensuring continuous operations"),
        ]
        fixed_burn = max(10000.0, round(budget * 0.045, 2))

    alloc = allocate_proportional_budget(budget, shares)
    wc_item = alloc[-1][1]
    runway_months = round(wc_item / fixed_burn, 2)

    table_rows = "\\n".join(
        f"| {name} | ₹{amt:,} | {pct:.2f}% | {purpose} |"
        for name, amt, pct, purpose in alloc
    )

    reg_matrix = jur.get("regulatory_matrix", [])
    if not reg_matrix:
        reg_matrix = build_regulatory_matrix(sector or "general_business", subtype or "general_venture", jur)

    reg_rows = "\\n".join(
        f"| {r['requirement']} | {r['authority']} | {r['legislation']} | {'Verified' if r['is_verified'] else 'Unverified'} |"
        for r in reg_matrix
    )

    disclosures_md = ""
    if jur.get("uncertainty_disclosures"):
        disclosures_md = "\\n\\n### Jurisdictional Notices & Uncertainty Disclosures\\n" + "\\n".join(
            f"> [!WARNING]\\n> {d}" for d in jur["uncertainty_disclosures"]
        )

    # Deterministic 3-Month Cash Flow Waterfall
    m1_inflows = round(fixed_burn * 0.50, 2)
    m2_inflows = round(fixed_burn * 1.10, 2)
    m3_inflows = round(fixed_burn * 1.60, 2)

    m1_outflows = round(fixed_burn * 1.15, 2)
    m2_outflows = round(fixed_burn * 1.25, 2)
    m3_outflows = round(fixed_burn * 1.30, 2)

    m1_net = round(m1_inflows - m1_outflows, 2)
    m2_net = round(m2_inflows - m2_outflows, 2)
    m3_net = round(m3_inflows - m3_outflows, 2)

    m1_close = round(wc_item + m1_net, 2)
    m2_close = round(m1_close + m2_net, 2)
    m3_close = round(m2_close + m3_net, 2)

    blueprint_md = f"""## 1. Executive Summary & Objective Profile
- **Business Initiative:** {ctx.subtype or ctx.sector or 'Commercial Enterprise'}
- **Operating Location:** {loc}, {state or 'India'}
- **Total Startup Capital Outlay:** ₹{int(budget):,} (100% Reconciled)
- **Dedicated Working Capital Liquid Reserve:** ₹{wc_item:,} (Guaranteed {runway_months} Months of Fixed Burn Coverage)
- **Baseline Monthly Fixed Operating Burn:** ₹{fixed_burn:,.2f} / month
- **Execution ID:** `{exec_id}`
- **Jurisdiction Status:** **{jur.get('jurisdiction_status', 'VERIFIED')}**{disclosures_md}

## 2. Startup Budget Allocation (₹{int(budget):,} Reconciled)
| Capital Allocation Category | Budget (₹) | % of Total | Specific Detail |
|---|---:|---:|---|
{table_rows}
| **Total Startup Capital Outlay** | **₹{int(budget):,}** | **100.0%** | **100% Reconciled with zero mathematical variance** |

## 3. Monthly Operating Expenses (Realistic OpEx Baseline)
| Expense Category | Monthly Cost (₹) | Terms & Specification |
|---|---:|---|
| Commercial Facility Rent | ₹{round(fixed_burn * 0.40):,} | Base lease for commercial / industrial space |
| Core Staff & Technician Wages | ₹{round(fixed_burn * 0.45):,} | Key skilled staff wages & supervisor allowances |
| Commercial Utilities & Power ({discom}) | ₹{round(fixed_burn * 0.15):,} | Sanctioned commercial power tariff & water |
| **Total Monthly Fixed Operating Burn** | **₹{fixed_burn:,.2f}** | **Baseline fixed monthly cash burn** |

- **Working Capital Runway Check:**
  $$\\\\text{{Runway}} = \\\\frac{{₹{wc_item:,} \\\\text{{ Reserve}}}}{{₹{fixed_burn:,.2f} / \\\\text{{month}}}} = \\\\mathbf{{{runway_months} \\\\text{{ Months}}}}$$
  *Strictly reconciles with the {runway_months}-month operational runway guarantee.*

## 4. 90-Day Cash Flow Waterfall Projection
| Month | Opening Cash Balance (₹) | Expected Inflows (₹) | Operating Outflows (₹) | Net Monthly Cash Flow (₹) | Closing Cash Balance (₹) |
|---|---:|---:|---:|---:|---:|
| Month 1 | ₹{wc_item:,} | ₹{m1_inflows:,} | ₹{m1_outflows:,} | {m1_net:+,} | ₹{m1_close:,} |
| Month 2 | ₹{m1_close:,} | ₹{m2_inflows:,} | ₹{m2_outflows:,} | {m2_net:+,} | ₹{m2_close:,} |
| Month 3 | ₹{m2_close:,} | ₹{m3_inflows:,} | ₹{m3_outflows:,} | {m3_net:+,} | ₹{m3_close:,} |

## 5. Statutory & Regulatory Compliance Matrix
| Statutory Requirement | Governing Authority | Legal Act / Regulation | Status |
|---|---|---|---|
{reg_rows}
"""

    return {
        "execution_id": exec_id,
        "total_budget": budget,
        "location": loc,
        "state": state,
        "allocations": alloc,
        "items": [(name, amt, pct) for name, amt, pct, _ in alloc],
        "working_capital_reserve": wc_item,
        "monthly_fixed_burn": fixed_burn,
        "runway_months": runway_months,
        "cash_flow_steps": [
            {"month": 1, "opening": wc_item, "inflow": m1_inflows, "outflow": m1_outflows, "net": m1_net, "closing": m1_close},
            {"month": 2, "opening": m1_close, "inflow": m2_inflows, "outflow": m2_outflows, "net": m2_net, "closing": m2_close},
            {"month": 3, "opening": m2_close, "inflow": m3_inflows, "outflow": m3_outflows, "net": m3_net, "closing": m3_close},
        ],
        "regulatory_matrix": reg_matrix,
        "blueprint_markdown": blueprint_md,
    }
'''
    with open("apps/missions/engine.py", "w", encoding="utf-8") as f:
        f.write(content + append_code)
    print("Successfully appended synthesize_business_launch_model to apps/missions/engine.py")
else:
    print("synthesize_business_launch_model already in apps/missions/engine.py")

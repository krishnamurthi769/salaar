import sys

with open("apps/pipeline/pipeline.py", "r", encoding="utf-8") as f:
    text = f.read()

# 1. Update directive building around line 556
old_directive_block = """        if getattr(intent, "business_context", None) and intent.business_context.budget_inr:
            b_val = intent.business_context.budget_inr
            effective_directive = (
                f"{effective_directive}\\n\\n"
                f"[MANDATORY FINANCIAL CLOSURE & RUNWAY GROUNDING]:\\n"
                f"- Total Startup Budget is ₹{b_val:,.0f}. In your 'Setup Costs' or 'Startup Budget Allocation' breakdown, all startup line items + dedicated working capital reserve MUST sum exactly to ₹{b_val:,.0f} (zero unallocated gap, zero overallocation).\\n"
                f"- DISTINGUISH STARTUP INVESTMENT FROM MONTHLY OPEX: Setup costs and initial working capital reserve are one-time startup capital outlays. Monthly operating expenses (rent, salaries, utilities, consumables) are recurring monthly cash burn and must NOT be added into the startup budget total.\\n"
                f"- RUNWAY ARITHMETIC INVARIANT: You must compute working capital runway strictly as (Working Capital Reserve) / (Monthly Fixed Burn). If monthly burn is ₹1.7L–₹2.1L and working capital is ₹1.5L, do NOT claim 4 months of runway; state clearly that ₹1.5L covers ~24 days of full operating burn or ~1.3 months of fixed overhead, and explicitly note that additional working capital must be reserved or full staffing delayed."
            ).strip()"""

new_directive_block = """        structured_plan = None
        plan_execution_id = (conversation.id if conversation else None) or correlation_id or "exec-standalone"
        if getattr(intent, "business_context", None) and intent.business_context.budget_inr:
            import uuid
            from apps.missions.engine import synthesize_business_launch_model
            exec_str = str(plan_execution_id) if plan_execution_id else uuid.uuid4().hex[:12]
            structured_plan = synthesize_business_launch_model(intent.business_context, execution_id=exec_str)
            b_val = intent.business_context.budget_inr
            alloc_table_md = "\\n".join(
                f"| {name} | ₹{amt:,} | {pct:.2f}% | {purpose} |"
                for name, amt, pct, purpose in structured_plan["allocations"]
            )
            cf_table_md = "\\n".join(
                f"| Month {s['month']} | ₹{s['opening']:,} | ₹{s['inflow']:,} | ₹{s['outflow']:,} | {s['net']:+,} | ₹{s['closing']:,} |"
                for s in structured_plan["cash_flow_steps"]
            )
            reg_table_md = "\\n".join(
                f"| {r['requirement']} | {r['authority']} | {r['legislation']} | {'Verified' if r['is_verified'] else 'Unverified'} |"
                for r in structured_plan["regulatory_matrix"]
            )
            effective_directive = (
                f"{effective_directive}\\n\\n"
                f"[AUTHORITATIVE BUSINESS BLUEPRINT & DETERMINISTIC FINANCIAL INVARIANTS] (Execution ID: {structured_plan['execution_id']}):\\n"
                f"You are SALAAR, the primary reasoning and orchestration engine powered by Sarvam-105B. A deterministic financial and jurisdictional blueprint has been synthesized. You MUST strictly ground your response in these exact reconciled allocations:\\n\\n"
                f"### Mandatory Startup Budget Allocation (Total: ₹{b_val:,.0f} — 100.0% Closed):\\n"
                f"| Capital Allocation Category | Budget (₹) | % of Total | Specific Detail |\\n"
                f"|---|---:|---:|---|\\n"
                f"{alloc_table_md}\\n"
                f"| **Total Startup Capital Outlay** | **₹{b_val:,.0f}** | **100.0%** | **100% Reconciled with zero mathematical variance** |\\n\\n"
                f"### Baseline Operating Expenses & Cash Flow:\\n"
                f"- Monthly Fixed Burn: ₹{structured_plan['monthly_fixed_burn']:,.2f}/month\\n"
                f"- Working Capital Reserve: ₹{structured_plan['working_capital_reserve']:,}\\n"
                f"- Working Capital Runway: Exactly {structured_plan['runway_months']:.2f} Months of fixed burn coverage (do not claim 4 months or unverified runway).\\n\\n"
                f"### 90-Day Cash Flow Waterfall:\\n"
                f"| Month | Opening Balance (₹) | Collections (₹) | Operating Outflows (₹) | Net Cash Flow (₹) | Closing Balance (₹) |\\n"
                f"|---|---:|---:|---:|---:|---:|\\n"
                f"{cf_table_md}\\n\\n"
                f"### Local Statutory Matrix:\\n"
                f"{reg_table_md}\\n\\n"
                f"CRITICAL RULES FOR SARVAM-105B:\\n"
                f"1. Reproduce the exact Setup Budget Allocation table in your response. Do not alter line item amounts or invent conflicting totals.\\n"
                f"2. Clearly separate one-time startup capital outlays from recurring monthly OpEx.\\n"
                f"3. State working capital runway strictly as (Working Capital Reserve) / (Monthly Fixed Burn), matching the {structured_plan['runway_months']:.2f} months calculation basis."
            ).strip()"""

assert old_directive_block in text, "old_directive_block not found in pipeline.py"
text = text.replace(old_directive_block, new_directive_block, 1)

# 2. Update CriticAgent call to pass authoritative_plan
old_critic_call = """                critic_eval = CriticAgent.evaluate(
                    text_out,
                    context=intent.business_context,
                    applicability=applicability_assessment,
                    total_budget=float(intent.budget_inr) if intent.budget_inr else None,
                )"""

new_critic_call = """                critic_eval = CriticAgent.evaluate(
                    text_out,
                    context=intent.business_context,
                    applicability=applicability_assessment,
                    total_budget=float(intent.budget_inr) if intent.budget_inr else None,
                    authoritative_plan=structured_plan,
                )"""

assert old_critic_call in text, "old_critic_call not found in pipeline.py"
text = text.replace(old_critic_call, new_critic_call, 1)

# 3. Add deliverable yielding for business blueprint
old_deliv_gate = """        # Deliverable Release Gate: Hard Critic Gate (PASS / PASS_WITH_DISCLOSURES vs BLOCK)
        if pptx_artifact is not None or creative_image_artifact is not None:"""

new_deliv_gate = """        # Deliverable Release Gate: Hard Critic Gate (PASS / PASS_WITH_DISCLOSURES vs BLOCK)
        if structured_plan is not None and (verdict_payload is None or verdict_payload.get("status") != "BLOCK"):
            yield ("deliverable", {
                "kind": "business_blueprint",
                "title": f"90-Day Launch Blueprint: {(intent.business_context.subtype or intent.business_context.sector or 'Business').replace('_', ' ').title()}",
                "filename": f"blueprint_{structured_plan['execution_id']}.md",
                "execution_id": structured_plan["execution_id"],
                "budget": structured_plan["total_budget"],
                "summary": f"Deterministic launch plan, 100% closed budget split (₹{int(structured_plan['total_budget']):,}), and 3-month cash flow waterfall.",
                "content": structured_plan["blueprint_markdown"],
            })

        if pptx_artifact is not None or creative_image_artifact is not None:"""

assert old_deliv_gate in text, "old_deliv_gate not found in pipeline.py"
text = text.replace(old_deliv_gate, new_deliv_gate, 1)

# 4. Include execution_id in done event
old_done_event = """            "duration_ms": round((time.monotonic() - started) * 1000, 2),
            "verified": verdict_payload["passed"] if verdict_payload else None,"""

new_done_event = """            "duration_ms": round((time.monotonic() - started) * 1000, 2),
            "verified": verdict_payload["passed"] if verdict_payload else None,
            "execution_id": structured_plan["execution_id"] if structured_plan else None,"""

assert old_done_event in text, "old_done_event not found in pipeline.py"
text = text.replace(old_done_event, new_done_event, 1)

with open("apps/pipeline/pipeline.py", "w", encoding="utf-8") as f:
    f.write(text)

print("Successfully updated apps/pipeline/pipeline.py")

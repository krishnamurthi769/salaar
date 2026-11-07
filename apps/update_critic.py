import sys

with open("apps/guardrails/critic.py", "r", encoding="utf-8") as f:
    text = f.read()

# Update signature of evaluate
old_sig = """    @classmethod
    def evaluate(
        cls,
        text: str,
        *,
        context: BusinessContext,
        applicability: ApplicabilityAssessment | None = None,
        total_budget: float | None = None,
    ) -> CriticEvaluation:"""

new_sig = """    @classmethod
    def evaluate(
        cls,
        text: str,
        *,
        context: BusinessContext,
        applicability: ApplicabilityAssessment | None = None,
        total_budget: float | None = None,
        authoritative_plan: dict | None = None,
    ) -> CriticEvaluation:"""

assert old_sig in text, "old_sig not found in apps/guardrails/critic.py"
text = text.replace(old_sig, new_sig, 1)

old_scan = """        fin_report = FinancialInvariantValidator.scan_text_and_tables(
            text, total_budget=total_budget or (float(context.budget_inr) if context.budget_inr else None)
        )"""

new_scan = """        fin_report = FinancialInvariantValidator.scan_text_and_tables(
            text,
            total_budget=total_budget or (float(context.budget_inr) if context.budget_inr else None),
            authoritative_plan=authoritative_plan,
        )"""

assert old_scan in text, "old_scan not found in apps/guardrails/critic.py"
text = text.replace(old_scan, new_scan, 1)

with open("apps/guardrails/critic.py", "w", encoding="utf-8") as f:
    f.write(text)

print("Successfully updated apps/guardrails/critic.py")

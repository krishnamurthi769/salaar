"""DEF-CC-043 (SIGN-46, CC_FINISH_SPEC.md item 1): one retry with the checks' feedback.

When an answer is held back ONLY because of money figures no source states, budget arithmetic that does not add up
(the Critic's financial rules), and/or claims the sources do not support, SALAAR writes the answer once more. The
model gets its first draft and a short instruction that says, in plain words, what failed, taken from the checks' own
findings. The new answer goes through the same two checks, unchanged, and is released only if it passes as that exact
text. At most one retry per answer. Never for a data leak, an answer outside SALAAR's scope, a copy of SALAAR's
instructions, or any other Critic dimension (geography, business model, evidence). The first draft is never shown,
sent or saved; only rule names and counts are logged.

The gate is not changed (its files are pinned by a hash test): this only decides what text to put in front of it.
"""
from __future__ import annotations

from apps.llm.types import ChatMessage

MAX_ITEMS = 6           # findings and sentences quoted per cause: the instruction stays short
MAX_SENTENCE = 220


def _financial_errors(critic_eval) -> list:
    return [f for f in (getattr(critic_eval, "findings", None) or [])
            if getattr(f, "severity", "") == "ERROR" and getattr(f, "dimension", "") == "financial"]


def causes(verdict, payload: dict | None, critic_eval) -> list[str]:
    """Why the answer is held back, if it may be retried; [] when it may not.

    Read defensively: anything that is not a full verdict is never retried (and never crashes)."""
    if not payload or payload.get("status") != "BLOCK":
        return []
    if (getattr(verdict, "pii_leaks", None) or getattr(verdict, "scope_ok", True) is False
            or getattr(verdict, "instructions_echoed", False)):
        return []
    found: list[str] = []
    if critic_eval is not None and not getattr(critic_eval, "passed", True):
        errors = [f for f in (getattr(critic_eval, "findings", None) or []) if getattr(f, "severity", "") == "ERROR"]
        if not errors or len(_financial_errors(critic_eval)) != len(errors):
            return []                       # another Critic dimension failed: not ours to fix
        found.append("budget_arithmetic")
    if getattr(verdict, "unsourced_money", None):
        found.append("unsourced_money")
    if getattr(verdict, "faithfulness_blocked", False):
        found.append("unsupported_claims")
    if getattr(verdict, "contradicted", None):
        found.append("contradicted_figure")        # DEF-CC-025 (SIGN-49): a figure the documents give for another item
    return found


#: SIGN-47 T4: the Critic's findings that mean "a table could not be read" (DEF-CC-060), not arithmetic.
UNREADABLE_TABLE_RULES = frozenset({"MALFORMED_JSON_TABLE", "TRUNCATED_MARKDOWN_TABLE"})


def progress_message(found: list[str]) -> str:
    """What the founder reads while SALAAR writes the answer again."""
    if "budget_arithmetic" in found or "unsourced_money" in found:
        return "SALAAR is fixing figures that didn't add up…"
    if "contradicted_figure" in found:
        return "SALAAR is fixing figures that didn't match your documents…"
    return "SALAAR is fixing claims its sources don't support…"


def _short(sentence: str) -> str:
    s = " ".join(str(sentence).split())
    return s if len(s) <= MAX_SENTENCE else s[:MAX_SENTENCE - 1] + "…"


def feedback(verdict, critic_eval, found: list[str]) -> str:
    """The instruction: what failed, in plain words, from the checks' own findings."""
    lines = ["Your answer was checked before the founder could see it, and it failed these checks:"]
    if "budget_arithmetic" in found:
        errors = _financial_errors(critic_eval)
        unreadable = [f for f in errors if getattr(f, "issue", "") in UNREADABLE_TABLE_RULES]
        arithmetic = [f for f in errors if f not in unreadable]
        if unreadable:
            # SIGN-47 T4: the checker could not read a table at all; "make the figures agree" would not help.
            lines.append("- A table in your answer could not be read. Write every ```table block as valid JSON only, "
                         'with nothing between ```table and the opening {: {"title": "...", "columns": ["..."], '
                         '"rows": [["...", "..."]]}. Or write the table as a plain markdown table.')
        seen: list[str] = []
        for f in arithmetic:
            detail = _short(getattr(f, "detail", "") or getattr(f, "issue", ""))
            if detail and detail not in seen:
                seen.append(detail)
        for detail in seen[:MAX_ITEMS]:
            lines.append(f"- {detail}")
        if arithmetic:
            lines.append("Make every budget figure agree: the lines must add up to the total, the percentages to "
                         "100%, and the runway must follow from the reserve and the monthly costs you state.")
    if "contradicted_figure" in found:
        contradicted = list(getattr(verdict, "contradicted", None) or [])
        lines.append(f"- {len(contradicted)} statement(s) give an amount that the founder's documents state for a "
                     "different item:")
        lines.extend(f'  - "{_short(s)}"' for s in contradicted[:MAX_ITEMS])
        lines.append("Use the amount the documents give for that item, and say which item each amount belongs to.")
    if "unsourced_money" in found:
        money = list(getattr(verdict, "unsourced_money", None) or [])
        lines.append(f"- {len(money)} rupee amount(s) appear in no source and are not worked out from the founder's "
                     "figures:")
        lines.extend(f'  - "{_short(s)}"' for s in money[:MAX_ITEMS])
        lines.append("Remove each such amount, or show how it is worked out from figures the founder or the sources "
                     "gave (the sum written out).")
    if "unsupported_claims" in found:
        unsupported = list(getattr(verdict, "unsupported", None) or [])
        lines.append(f"- {len(unsupported)} statement(s) are not supported by the sources:")
        lines.extend(f'  - "{_short(s)}"' for s in unsupported[:MAX_ITEMS])
        lines.append("Say only what the sources support or what is clearly general advice.")
    lines.append("Write the whole answer again, fixed. Keep everything that was right, the same structure and the "
                 "founder's language. Do not mention these checks or that this is a second version.")
    return "\n".join(lines)


def messages(original: list[ChatMessage], draft: str, instruction: str) -> list[ChatMessage]:
    """The same request, the first draft as the model's own turn, then the instruction."""
    return [*original, ChatMessage(role="assistant", content=draft), ChatMessage(role="user", content=instruction)]

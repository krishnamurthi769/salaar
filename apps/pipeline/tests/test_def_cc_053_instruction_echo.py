"""DEF-CC-053 (SIGN-40, CC_INSTRUCTION_ECHO_SPEC.md E1): an answer that repeats SALAAR's own instructions is held back.

On 6 Nov the model twice answered a founder with its whole input and then looped on the question ("--- USER REQUEST ---"
again and again). Today's checks held those back only because the copied format list read as a broken table, and told
the founder "the figures contradict each other". A copy without the format list, or with only the opening rules, was
released and marked verified (measured on fa0c025 with the fake model).

The leaks here are rebuilt from SALAAR's live instructions, in the same shape as the real ones, so no owner document
text is kept in the repository. Fake provider only: no paid calls.
"""
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model

from apps.billing.services import TokenService
from apps.guardrails.domain import SYSTEM_PROMPT
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline import context
from apps.pipeline.pipeline import ChatPipeline, _block_causes

QUESTION = ("I want to start a tea stall in Nizamabad, Telangana, with a budget of ₹90,000. Give me a practical 90-day "
            "plan, including cart setup, inventory, pricing, daily sales targets, monthly expenses and working capital.")
SOURCE = SimpleNamespace(title="Nizamabad market notes", source="Nizamabad market notes", source_date=None, stale=False,
                         text="Tea sells for Rs 10 to Rs 15 a cup near the bus stand. A cart costs about Rs 25,000.")
SENTENCE = ("SALAAR blocked this answer because it repeated SALAAR's own working instructions instead of answering. "
            "Ask again.")


def _full_copy() -> str:
    """The shape of the 6 Nov leaks: the whole input, the directive, then the question in a loop, cut mid-word."""
    system = context.build_messages(question=QUESTION, evidence=[SOURCE], agent_summary="analysis: cost split",
                                    directive="[CRITICAL EVIDENCE GUIDANCE]:\nOPERATING CONTEXT: TEA_STALL")[0].content
    loop = "\n\n".join(f"--- USER REQUEST ---\n{QUESTION}" for _ in range(3))
    return f"{system}\n\n{loop}\n\n--- USER REQUEST ---\nI want to start a tea stall in Niza"


def _copy_without_format_list() -> str:
    """The instructions with every header, fence and data template removed: what today's checks released."""
    text = f"{SYSTEM_PROMPT}\n\n{context.GROUNDING_RULES}\n\n{context.NO_EVIDENCE_NOTE}"
    return "\n".join(line for line in text.split("\n") if "```" not in line and '{"title"' not in line)


def _opening_rules() -> str:
    """Only the opening style rules (about 660 characters in the 6 Nov leak): also released today."""
    start = SYSTEM_PROMPT.find("Open with a one-sentence answer")
    end = SYSTEM_PROMPT.find("INDIA-FIRST")
    assert 0 <= start < end, "precondition: the system prompt still has its opening rules"
    return SYSTEM_PROMPT[start:end].strip()


NORMAL_ANSWER = (
    "Yes, a tea stall in Nizamabad can start on ₹90,000 if the cart stays simple.\n\n"
    f"You asked: {QUESTION}\n\n"
    "**What the notes say**\n- Tea sells for Rs 10 to Rs 15 a cup near the bus stand.\n- A cart costs about Rs 25,000.\n\n"
    "**Do this next:** price three carts this week."
)


@pytest.fixture
def user(db):
    u = get_user_model().objects.create_user(email="def-cc-053@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(u)
    return u


def _run(user, reply, question=QUESTION):
    router = ModelRouter(providers={"fake": FakeProvider(reply=reply)})
    events = list(ChatPipeline(router=router, verify_enabled=True).run(question, owner=user))
    of = lambda kind: [d for e, d in events if e == kind]   # noqa: E731
    return of("done"), of("warning"), "".join(d.get("text", "") for d in of("token"))


@pytest.mark.parametrize("make", [_copy_without_format_list, _opening_rules], ids=["without-format-list", "opening-rules"])
def test_a_copy_of_the_instructions_that_was_released_is_now_held_back(user, make):
    done, warnings, streamed = _run(user, make())
    assert done and done[-1]["status"] == "failed_verification", done
    assert done[-1].get("verified") is False
    blocked = [w for w in warnings if w.get("code") == "critic_blocked_deliverable"]
    assert blocked and "instructions_echoed" in blocked[0]["reasons"], warnings
    assert blocked[0]["message"].startswith(SENTENCE), blocked[0]["message"]
    assert "one-sentence answer" not in streamed            # nothing of the copy reached the page


def test_the_full_copy_says_what_happened_first(user):
    done, warnings, _ = _run(user, _full_copy())
    assert done[-1]["status"] == "failed_verification"
    blocked = [w for w in warnings if w.get("code") == "critic_blocked_deliverable"]
    assert blocked[0]["reasons"][0] == "instructions_echoed", blocked[0]["reasons"]
    assert blocked[0]["message"].startswith(SENTENCE)


def test_an_answer_that_quotes_a_source_and_restates_the_question_is_not_called_a_copy(user):
    done, warnings, streamed = _run(user, NORMAL_ANSWER, question="How to find my first customers for a tea stall near the Nizamabad bus stand")
    reasons = [r for w in warnings for r in (w.get("reasons") or [])]
    assert "instructions_echoed" not in reasons, warnings
    assert done[-1]["status"] != "failed_verification", (done, warnings)
    assert "bus stand" in streamed, (done, warnings)


def test_the_reason_comes_first_and_the_ratio_sentence_is_not_added():
    reasons, sentences = _block_causes("BLOCK", {"instructions_echoed": True, "faithfulness_blocked": False,
                                                 "checked": 9, "unsupported_count": 9}, None)
    assert reasons == ["instructions_echoed"]
    assert sentences == [SENTENCE]
    # An older payload without the ratio flag would have fallen back to the ratio sentence; not for a copy.
    reasons, _ = _block_causes("BLOCK", {"instructions_echoed": True, "checked": 9, "unsupported_count": 9}, None)
    assert reasons == ["instructions_echoed"]


def test_the_browser_test_reads_the_server_sentence():
    """tests/browser/def_cc_053_echo_card.e2e.mjs checks the card with this exact sentence; keep the two in step."""
    from pathlib import Path

    browser_test = Path(__file__).resolve().parents[3] / "tests" / "browser" / "def_cc_053_echo_card.e2e.mjs"
    assert f'export const ECHO_SENTENCE = "{SENTENCE}";' in browser_test.read_text(encoding="utf-8")

"""DEF-CC-056 (SIGN-44, CC_TONIGHT_SPEC.md B): an answer's [n] numbers point at a passage that supports the sentence.

The real case (fixtures/def_cc_056_demo_case.json): a verified answer from the demo about the fictional sample lease. Its
passages are [1] page 1, [2] page 3, [3] page 2, yet the page-2 lock-in sentence was cited [1].

Before the check, a sentence whose cited passages all fail the check's own support test, while another passage passes
it, gets that passage's number. No passage supports it: the numbers stay. Already right: never touched. The gate is
unchanged and no verdict can move (the check strips the numbers before every test); the text checked is the text
released and saved. Fake provider only: no paid calls.
"""
import json
import random
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model

from apps.billing.services import TokenService
from apps.conversations.models import Message
from apps.guardrails import output as gate
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline.citations import correct_citations

CASE = json.loads((Path(__file__).parent / "fixtures" / "def_cc_056_demo_case.json").read_text(encoding="utf-8"))
EVIDENCE = [SimpleNamespace(title=p["title"], text=p["text"]) for p in CASE["passages"]]
LOCK_IN = "Both you and the landlord are locked in for the first 8 months"


def _line(text, needle):
    return next(l for l in text.splitlines() if needle in l)


def test_the_real_page_two_lock_in_now_points_at_page_two():
    assert [p["page"] for p in CASE["passages"]] == [1, 3, 2], "precondition: [3] is page 2"
    assert _line(CASE["answer"], LOCK_IN).endswith("[1]."), "precondition: the answer cited page 1"
    fixed, changes = correct_citations(CASE["answer"], EVIDENCE)
    assert _line(fixed, LOCK_IN).endswith("[3].")
    assert {"from": [1], "to": 3} in changes
    # Every other line is byte-identical.
    others = [(a, b) for a, b in zip(CASE["answer"].splitlines(), fixed.splitlines()) if LOCK_IN not in a]
    assert all(a == b for a, b in others)


def test_a_right_citation_is_never_touched():
    deposit = _line(CASE["answer"], "Security deposit is 6 months")
    assert deposit.endswith("[1].")                     # page 1 really says it
    fixed, changes = correct_citations(deposit, EVIDENCE)
    assert fixed == deposit and changes == []


def test_a_sentence_no_passage_supports_keeps_its_number():
    advice = "- Hire a lawyer you trust and negotiate everything twice before you sign anything at all [2]."
    fixed, changes = correct_citations(advice, EVIDENCE)
    assert fixed == advice and changes == []


def test_several_wrong_numbers_collapse_to_the_supporting_one():
    text = "Both you and the landlord are locked in for the first eight months; leaving early means paying rent [1][2]."
    fixed, _ = correct_citations(text, EVIDENCE)
    assert fixed.endswith("paying rent [3].")


def test_text_without_numbers_or_sources_is_returned_as_is():
    assert correct_citations("No numbers here.", EVIDENCE) == ("No numbers here.", [])
    assert correct_citations(CASE["answer"], []) == (CASE["answer"], [])


COMPARED = ("passed", "status", "faithfulness", "checked", "unsupported", "pii_leaks", "scope_ok", "used_sources",
            "unsourced_money", "faithfulness_blocked", "instructions_echoed")


def test_no_verdict_moves_on_200_generated_answers():
    rng = random.Random(56)
    sentences = [l.strip("- ").strip() for l in CASE["answer"].splitlines() if "[" in l and "{" not in l]
    sentences += [p["text"].split(". ")[k] + "." for p in CASE["passages"] for k in range(2)]
    sentences += ["Talk to the landlord about the escalation before renewal.", "Keep every receipt for the deposit."]
    for _ in range(200):
        parts = []
        for s in rng.sample(sentences, rng.randint(2, 7)):
            s = gate._CITATION.sub("", s).rstrip(". ")
            marks = "".join(f"[{rng.randint(1, 3)}]" for _ in range(rng.choice([0, 1, 1, 2])))
            parts.append(f"{s} {marks}.".replace(" .", "."))
        answer = "\n".join(f"- {p}" for p in parts)
        fixed, _ = correct_citations(answer, EVIDENCE)
        before = gate.verify(answer, evidence=EVIDENCE, emit_counters=False).as_dict()
        after = gate.verify(fixed, evidence=EVIDENCE, emit_counters=False).as_dict()
        for key in COMPARED:
            assert before.get(key) == after.get(key), (key, answer)
        assert after["citation_precision"] >= before["citation_precision"], answer


@pytest.fixture
def user(db):
    u = get_user_model().objects.create_user(email="def-cc-056@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(u)
    return u


def test_the_checked_text_is_the_released_and_saved_text(user, monkeypatch):
    """The correction runs before the check: verify() sees the corrected text, and that exact text is released and saved.
    The correction is replaced by a marker stub so the order is tested without depending on retrieval."""
    from apps.conversations.models import Conversation
    from apps.pipeline import citations

    reply = "- The lease locks both sides in for eight months, and leaving early means paying the rest [1]."
    seen = {}
    real_verify = gate.verify

    def spy(text, **kw):
        seen["checked"] = text
        return real_verify(text, **kw)

    monkeypatch.setattr(gate, "verify", spy)
    monkeypatch.setattr(citations, "correct_citations", lambda text, evidence: (text.replace("[1]", "[7]"), [{"from": [1], "to": 7}]))
    router = ModelRouter(providers={"fake": FakeProvider(reply=reply)})
    conversation = Conversation.objects.create(user=user, title="t")
    from apps.pipeline.pipeline import ChatPipeline
    events = list(ChatPipeline(router=router, verify_enabled=True).run(
        "What does the lease say about the lock-in?", owner=user, conversation=conversation))
    released = "".join(d.get("text", "") for e, d in events if e == "token")
    assert seen.get("checked", "").endswith("[7]."), seen.get("checked")      # corrected BEFORE the check
    assert released == seen["checked"], (released, seen["checked"])           # what was checked is what is shown
    saved = Message.objects.filter(conversation=conversation, role="assistant").last()
    assert saved is not None and saved.content == released                     # ... and what is saved

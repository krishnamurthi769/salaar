"""DEF-CC-025 (SIGN-49, CC_OPEN_LIST_2026-12-01.md; rule 12 - tighten only): a money figure the founder's documents
give for something else is not "checked".

Measured 2026-12-01 on `1c47ee8`: "The monthly rent is Rs 96,000 [1]" PASSED against a lease saying "Monthly rent is
Rs 48,000. The deposit is Rs 96,000": every number and enough words appeared somewhere in the source. Now, for each
money figure of a supported sentence, the source sentence around ANOTHER amount must not match the words next to that
figure in the claim better than every source sentence stating the figure itself; if it does, the answer is held back
with that reason. Applied last; it only raises a status to BLOCK, adds a note and a count, and moves no other field.

Known limits (the rule errs towards not blocking): a swap where both amounts sit next to the same word ("Rs 96,000 rent
each month and a Rs 48,000 deposit") and an amount whose own sentence mentions the claimed subject ("maintenance ...
payable with the rent") are not caught. No model, no network.
"""
import io
import random
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.guardrails import output
from apps.guardrails.figures import MONEY, Figure
from apps.guardrails.output import verify

COMPACT = "Monthly rent is Rs 48,000. The deposit is Rs 96,000, two months of rent."
LEASE = ("3. Monthly rent. Rs 48,000 per month, payable on or before the 5th of each month.\n"
         "4. Security deposit. Six (6) months' rent, Rs 2,88,000, refundable at the end of the lease.\n"
         "5. Maintenance. Rs 6,000 per month, payable with the rent.")


def _ev(text, i=1):
    return SimpleNamespace(title=f"lease page {i}", text=text)


def _check(answer, *sources, **kw):
    return verify(answer, evidence=[_ev(s, i) for i, s in enumerate(sources, 1)], emit_counters=False, **kw)


@pytest.mark.parametrize("answer,source", [
    ("The monthly rent is Rs 96,000 [1].", COMPACT),                       # the measured case
    ("Your monthly rent is Rs 2,88,000 [1].", LEASE),                      # the deposit quoted as the rent
    ("| Monthly rent | Rs 2,88,000 | due by the 5th |", LEASE),             # ...in a table row
    ("Monthly rent is ₹96,000 [1].", COMPACT),                             # written with ₹
])
def test_a_figure_the_documents_give_for_something_else_is_held_back(answer, source, monkeypatch):
    v = _check(answer, source)
    assert v.status == "BLOCK" and len(v.contradicted) == 1
    assert v.as_dict()["contradicted_count"] == 1
    assert not any(answer.strip("| ")[:20] in note for note in v.notes)    # the note quotes no answer text
    monkeypatch.setattr(output, "CONTRADICTION_RULE_ENABLED", False)
    assert _check(answer, source).status != "BLOCK"                        # before: it passed as checked


@pytest.mark.parametrize("answer,source", [
    ("The monthly rent is Rs 48,000 [1].", COMPACT),
    ("The deposit is Rs 96,000, which is two months of rent [1].", COMPACT),
    ("You pay Rs 48,000 rent each month and a Rs 96,000 deposit [1].", COMPACT),
    ("The rent of Rs 48,000 is half of the deposit of Rs 96,000 [1].", COMPACT),
    ("The security deposit is Rs 2,88,000 [1].", LEASE),
    ("Maintenance is Rs 6,000 per month [1].", LEASE),
    ("You must pay a deposit of six months' rent, which is Rs 2,88,000 [1].", LEASE),
    ("Rent is Rs 48,000 a month, due by the 5th [1].", LEASE),
    ("| Monthly rent | Rs 48,000 | due by the 5th |", LEASE),
])
def test_right_figures_are_not_touched(answer, source):
    v = _check(answer, source)
    assert v.status != "BLOCK" and v.contradicted == []
    assert "contradicted_count" not in v.as_dict()                         # the payload is exactly as before


@pytest.mark.parametrize("answer,source", [
    ("Rent is ₹96,000 a month [1].", COMPACT),                            # "month" is not "monthly": a tie
    ("You pay Rs 96,000 rent each month and a Rs 48,000 deposit [1].", COMPACT),   # both amounts sit by "rent"
    ("The rent is Rs 6,000 a month [1].", LEASE),                               # "maintenance ... with the rent"
])
def test_known_limits_are_not_caught_and_never_wrongly_blocked(answer, source):
    """Pinned so a change to them is seen: the rule errs towards not blocking (see the module docstring)."""
    assert _check(answer, source).contradicted == []


def test_the_founders_own_figure_is_never_called_contradicted():
    """A figure the founder gave is a restated input (Allowances A, C), not a claim about the document."""
    answer = "The monthly rent is Rs 96,000 [1]."
    assert _check(answer, COMPACT).contradicted                                   # a claim: caught
    assert _check(answer, COMPACT, given_figures=frozenset({Figure(MONEY, 96000.0)})).contradicted == []


def test_only_sentences_the_checks_called_supported_are_looked_at():
    """An unsupported sentence is already handled by the rules above; this rule never adds a second finding to it."""
    answer = "The monthly rent is Rs 96,000 and the GST on it is Rs 17,280 [1]."     # 17,280 is in no source
    v = _check(answer, COMPACT)
    assert v.unsupported and v.contradicted == []


# ------------------------------------------------------------------ rule 12: tighten only (property test)
SUBJECTS = [("monthly rent", 48000), ("security deposit", 288000), ("maintenance", 6000), ("brokerage fee", 24000)]
AMOUNTS = [48000, 96000, 288000, 6000, 24000, 12000]


def _inr(n):
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:]); head = head[:-2]
    return ",".join([head] + groups + [tail]) if head else ",".join(groups + [tail])


def _source(rng):
    lines = []
    for i, (subject, amount) in enumerate(rng.sample(SUBJECTS, rng.randint(2, 4)), 3):
        lines.append(rng.choice([f"{i}. {subject.capitalize()}. Rs {_inr(amount)} as agreed.",
                                 f"The {subject} is Rs {_inr(amount)}."]))
    return "\n".join(lines)


def _answer(rng):
    parts = []
    for _ in range(rng.randint(1, 3)):
        subject, amount = rng.choice(SUBJECTS)
        if rng.random() < 0.4:
            amount = rng.choice(AMOUNTS)
        parts.append(rng.choice([f"The {subject} is Rs {_inr(amount)} [1].", f"| {subject.title()} | Rs {_inr(amount)} |",
                                 f"Plan for the {subject} of ₹{_inr(amount)} before you sign [1].",
                                 "Ask the landlord to put every term in writing."]))
    return "\n".join(parts)


def test_the_rule_only_ever_raises_a_status_to_block(monkeypatch):
    rng = random.Random(25)
    raised = 0
    for _ in range(400):
        source, answer = _source(rng), _answer(rng)
        monkeypatch.setattr(output, "CONTRADICTION_RULE_ENABLED", False)
        before = _check(answer, source)
        monkeypatch.setattr(output, "CONTRADICTION_RULE_ENABLED", True)
        after = _check(answer, source)
        if after.status != before.status:
            assert after.status == "BLOCK", (answer, source)
            raised += 1
        if before.status == "BLOCK":
            assert after.status == "BLOCK"
        for key in ("faithfulness", "checked", "unsupported", "unsourced_money", "pii_leaks", "scope_ok",
                    "faithfulness_blocked", "instructions_echoed", "citation_precision"):
            assert getattr(before, key) == getattr(after, key), (key, answer)
        b, a = before.as_dict(), after.as_dict()
        for key in set(b) | set(a):
            if key not in ("status", "passed", "notes", "contradicted_count"):
                assert b.get(key) == a.get(key), key
        assert after.notes[:len(before.notes)] == before.notes or not after.contradicted
    assert raised > 0


# ------------------------------------------------------------------ through the real upload and pipeline
def _pdf(text):
    from reportlab.pdfgen import canvas
    buf = io.BytesIO(); c = canvas.Canvas(buf)
    for i, line in enumerate(text.split("\n")):
        c.drawString(40, 760 - 20 * i, line)
    c.showPage(); c.save()
    return buf.getvalue()


@pytest.mark.django_db
def test_the_founder_is_told_the_real_reason_and_sees_no_answer_text():
    from apps.billing.services import TokenService
    from apps.conversations.models import Conversation, ConversationAttachment
    from apps.llm.providers.fake import FakeProvider
    from apps.llm.router import ModelRouter
    from apps.pipeline.pipeline import ChatPipeline

    user = get_user_model().objects.create_user(email="def-cc-025@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(user)
    api = APIClient(); api.force_authenticate(user=user)
    res = api.post("/v1/attachments", {"file": SimpleUploadedFile("lease.pdf", _pdf(COMPACT.replace(". ", ".\n")),
                                                                  content_type="application/pdf")}, format="multipart")
    assert res.status_code == 201, res.content
    att = ConversationAttachment.objects.get(id=res.json()["id"])
    conversation = Conversation.objects.create(user=user, title="DEF-CC-025")
    router = ModelRouter(providers={"fake": FakeProvider(reply="The monthly rent is Rs 96,000 [1].")})
    events = list(ChatPipeline(router=router, verify_enabled=True).run(
        "What is my monthly rent?", owner=user, conversation=conversation, attachments=[att]))
    warning = [d for e, d in events if e == "warning" and d.get("code") == "critic_blocked_deliverable"]
    assert warning and warning[0]["reasons"][0] == "contradicted_figure", warning
    assert "1 figure(s) in it differ from what your documents state" in warning[0]["message"]
    wire = [d for e, d in events if e == "verification" and d.get("stage") == "answer"][-1]
    assert wire["contradicted_count"] == 1 and "96,000" not in str(wire)   # DEF-009-C: no answer text on the wire
    assert not [d for e, d in events if e == "token"]
    stored = conversation.messages.filter(role="assistant").order_by("-seq").first().content
    assert stored.startswith("[DELIVERABLE BLOCKED") and "96,000" not in stored

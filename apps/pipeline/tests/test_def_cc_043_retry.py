"""DEF-CC-043 (SIGN-46, CC_FINISH_SPEC.md item 1): one retry with the checks' feedback.

A founder who asked about money often got nothing: an invented rupee figure, budget lines that did not add up, or
claims the sources do not support held the whole answer back. Now, when those are the ONLY causes, SALAAR writes the
answer once more, telling the model in plain words what failed (from the checks' own findings), and releases the new
answer only if the same, unchanged checks pass it as that exact text. Never for a data leak, an out-of-scope answer, a
copy of SALAAR's instructions or another Critic dimension. The first draft is never shown, sent or saved.

Fake model only: no paid calls.
"""
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.conversations.models import Conversation, ConversationAttachment, Message
from apps.llm.errors import ProviderTimeout
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline import retry
from apps.pipeline.pipeline import ChatPipeline

RENT = "- The monthly rent for the shop is Rs 18,000, due on the 5th [1]."
INVENTED = "- Budget about ₹75,000 for marketing in the first month."
FIRST = f"**What the lease says**\n{RENT}\n\n**What to plan for**\n{INVENTED}\n\n**Do this next:** confirm the due date."
FIXED = (f"**What the lease says**\n{RENT}\n\n**What to plan for**\n- Set your marketing budget once you know your "
         "monthly costs.\n\n**Do this next:** confirm the due date.")
LEAK = FIRST + "\n\nWrite to the landlord's lawyer at lawyer.private@firm.test for the draft."
QUESTION = "What does this lease mean for my first month?"


def _lease_pdf() -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO(); c = canvas.Canvas(buf)
    c.drawString(72, 750, "Monthly rent for the shop is Rs 18,000, due on the 5th of each month.")
    c.drawString(72, 726, "The security deposit is two months of rent.")
    c.showPage(); c.save()
    return buf.getvalue()


class SeqFake(FakeProvider):
    """The fake model: the n-th answer stream writes replies[n]; `fail_on` makes that stream fail."""

    def __init__(self, replies, fail_on=None):
        super().__init__(reply=replies[0])
        self.replies, self.fail_on, self.streams, self.order = list(replies), fail_on, [], []

    def stream(self, messages, **kw):
        n = len(self.streams)
        self.streams.append(messages)
        if self.fail_on == n:
            raise ProviderTimeout("simulated provider timeout")
        words = self.replies[min(n, len(self.replies) - 1)].split(" ")
        try:
            for i, word in enumerate(words):
                yield word if i == 0 else " " + word
        finally:
            self.order.append(f"stream {n} ended")


@pytest.fixture
def lease(db):
    from apps.billing.services import TokenService
    user = get_user_model().objects.create_user(email="def-cc-043@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(user)
    api = APIClient(); api.force_authenticate(user=user)
    res = api.post("/v1/attachments", {"file": SimpleUploadedFile("lease.pdf", _lease_pdf(), content_type="application/pdf")},
                   format="multipart")
    assert res.status_code == 201, res.content
    return user, ConversationAttachment.objects.get(id=res.json()["id"])


def _run(lease, fake):
    user, att = lease
    conversation = Conversation.objects.create(user=user, title="DEF-CC-043")
    events = list(ChatPipeline(router=ModelRouter(providers={"fake": fake}), verify_enabled=True)
                  .run(QUESTION, owner=user, conversation=conversation, attachments=[att]))
    saved = list(Message.objects.filter(conversation__user=user, role="assistant").values_list("content", flat=True))
    return events, saved


def _steps(events):
    return [(d.get("step"), d.get("message")) for e, d in events if e == "lifecycle" and d.get("stage") == "VERIFICATION"]


def _done(events):
    return [d for e, d in events if e == "done"][-1]


def test_precondition_the_first_draft_alone_is_held_back_for_money(lease):
    events, _ = _run(lease, SeqFake([FIRST], fail_on=1))      # the retry fails: what the first draft gets today
    assert _done(events)["status"] == "failed_verification"
    reasons = [d for e, d in events if e == "warning" and d.get("code") == "critic_blocked_deliverable"][0]["reasons"]
    assert "unsourced_money" in reasons and "data_leak" not in reasons


def test_the_answer_is_written_again_with_what_failed_and_released(lease):
    fake = SeqFake([FIRST, FIXED])
    events, saved = _run(lease, fake)
    done = _done(events)
    assert done["status"] == "done" and done["retried"] is True
    assert [d["text"] for e, d in events if e == "token"] == [FIXED]
    assert saved == [FIXED]
    # What the founder reads meanwhile, in order.
    steps = _steps(events)
    assert ("fixing", "SALAAR is fixing figures that didn't add up…") in steps
    assert steps.index(("checking", "Checking the answer again.")) > steps.index(
        ("fixing", "SALAAR is fixing figures that didn't add up…"))
    assert steps[-1][0] == "checked"
    # The model got its own draft and the instruction quoting what failed.
    assert len(fake.streams) == 2
    retry_msgs = fake.streams[1]
    assert retry_msgs[-2].role == "assistant" and "₹75,000" in retry_msgs[-2].text_content
    instruction = retry_msgs[-1].text_content
    assert retry_msgs[-1].role == "user" and "rupee amount" in instruction and "₹75,000 for marketing" in instruction
    assert [m.text_content for m in retry_msgs[:-2]] == [m.text_content for m in fake.streams[0]]


def test_the_first_draft_never_reaches_the_browser_or_the_database(lease):
    events, saved = _run(lease, SeqFake([FIRST, FIXED]))
    assert "75,000" not in json.dumps([d for _, d in events], ensure_ascii=False)
    assert not any("75,000" in s for s in saved)


def test_at_most_one_retry_and_the_second_check_is_final(lease):
    fake = SeqFake([FIRST, FIRST, FIXED])
    events, saved = _run(lease, fake)
    assert len(fake.streams) == 2
    assert _done(events)["status"] == "failed_verification" and "retried" not in _done(events)
    assert not [d for e, d in events if e == "token"]
    assert len(saved) == 1 and saved[0].startswith("[DELIVERABLE BLOCKED") and "75,000" not in saved[0]


def test_a_failed_retry_leaves_the_answer_held_back_as_today(lease):
    fake = SeqFake([FIRST, FIXED], fail_on=1)
    events, _ = _run(lease, fake)
    assert _done(events)["status"] == "failed_verification"
    assert not [d for e, d in events if e == "token"]


def test_a_data_leak_is_never_retried(lease):
    fake = SeqFake([LEAK, FIXED])
    events, _ = _run(lease, fake)
    assert len(fake.streams) == 1
    assert _done(events)["status"] == "failed_verification"
    assert "fixing" not in [s for s, _ in _steps(events)]


def test_a_passing_answer_is_written_once_and_its_stream_is_unchanged(lease):
    fake = SeqFake([FIXED, FIRST])
    events, _ = _run(lease, fake)
    assert len(fake.streams) == 1
    assert _done(events)["status"] == "done" and "retried" not in _done(events)
    assert [s for s, _ in _steps(events)] == ["checking", "checked"]


def test_the_retry_is_counted_in_usage_like_any_model_call(lease):
    events, _ = _run(lease, SeqFake([FIRST, FIXED]))
    usage = [d for e, d in events if e == "usage"][-1]
    assert usage["tokens_out"] >= len(FIRST.split()) + len(FIXED.split()) - 2, usage


def test_stop_during_the_retry_really_stops(lease, settings, monkeypatch):
    settings.CHAT_PROGRESS_INTERVAL_SECONDS = 0
    user, att = lease
    fake = SeqFake([FIRST, FIXED])
    persist = ChatPipeline._persist_assistant

    def recorded(self, conversation, content, **kw):
        fake.order.append("saved")
        return persist(self, conversation, content, **kw)
    monkeypatch.setattr(ChatPipeline, "_persist_assistant", recorded)
    run = ChatPipeline(router=ModelRouter(providers={"fake": fake}), verify_enabled=True) \
        .run(QUESTION, owner=user, conversation=Conversation.objects.create(user=user, title="t"), attachments=[att])
    fixing = 0
    for event, data in run:
        fixing += event == "lifecycle" and data.get("step") == "fixing"
        if fixing == 2:                      # the retry is writing: Stop now
            break
    run.close()
    saved = list(Message.objects.filter(conversation__user=user, role="assistant").values_list("content", flat=True))
    assert len(saved) == 1 and "Stopped by you" in saved[0]
    # The model's retry stream is closed (it stops writing) before the stop is charged and saved.
    assert fake.order == ["stream 0 ended", "stream 1 ended", "saved"], fake.order


# ------------------------------------------------------------------ which answers may be retried
def _verdict(**kw):
    base = dict(pii_leaks=[], scope_ok=True, instructions_echoed=False, unsourced_money=[], faithfulness_blocked=False,
                unsupported=[])
    return SimpleNamespace(**{**base, **kw})


def _finding(dimension="financial", severity="ERROR", issue="BUDGET_SUM_RECONCILIATION",
             detail="Sum of budget lines (₹5,20,000) does not match total allocated budget (₹5,00,000)"):
    return SimpleNamespace(dimension=dimension, severity=severity, issue=issue, detail=detail)


def _critic(*findings):
    return SimpleNamespace(passed=not any(f.severity == "ERROR" for f in findings), findings=list(findings))


BLOCK = {"status": "BLOCK"}


@pytest.mark.parametrize("verdict,payload,critic,expected", [
    (_verdict(unsourced_money=["x"]), BLOCK, None, ["unsourced_money"]),
    (_verdict(faithfulness_blocked=True, unsupported=["x"]), BLOCK, None, ["unsupported_claims"]),
    (_verdict(), BLOCK, _critic(_finding()), ["budget_arithmetic"]),
    (_verdict(unsourced_money=["x"]), BLOCK, _critic(_finding(), _finding(severity="WARNING", dimension="geography")),
     ["budget_arithmetic", "unsourced_money"]),
    (_verdict(unsourced_money=["x"], pii_leaks=["email"]), BLOCK, None, []),
    (_verdict(unsourced_money=["x"], scope_ok=False), BLOCK, None, []),
    (_verdict(unsourced_money=["x"], instructions_echoed=True), BLOCK, None, []),
    (_verdict(), BLOCK, _critic(_finding(), _finding(dimension="geography", issue="Geographic Contamination Detected")), []),
    (_verdict(), BLOCK, _critic(_finding(dimension="business_model")), []),
    (_verdict(unsourced_money=["x"]), {"status": "PASS_WITH_DISCLOSURES"}, None, []),
    (_verdict(), BLOCK, None, []),
    (SimpleNamespace(), BLOCK, None, []),
])
def test_only_money_arithmetic_and_unsupported_claims_are_retried(verdict, payload, critic, expected):
    assert retry.causes(verdict, payload, critic) == expected


def test_the_instruction_says_what_failed_in_plain_words():
    critic = _critic(*[_finding(detail=f"Sum of budget lines (₹{i},00,000) does not match") for i in range(1, 10)],
                     _finding(dimension="geography", severity="WARNING", detail="not ours"))
    text = retry.feedback(_verdict(unsourced_money=["Spend ₹75,000 on ads."]), critic,
                          ["budget_arithmetic", "unsourced_money"])
    assert "Sum of budget lines (₹1,00,000) does not match" in text and "not ours" not in text
    assert text.count("Sum of budget lines") == retry.MAX_ITEMS
    assert '"Spend ₹75,000 on ads."' in text and "add up to the total" in text
    assert "BUDGET_SUM_RECONCILIATION" not in text          # plain words, not rule ids
    assert retry.progress_message(["unsupported_claims"]) == "SALAAR is fixing claims its sources don't support…"


def test_the_gate_is_unchanged():
    """This item must not touch the gate: its two files are pinned (as of DEF-CC-025b, after the gate's own rule-12 changes)."""
    root = Path(__file__).resolve().parents[3] / "apps" / "guardrails"
    digest = {n: hashlib.sha256((root / n).read_bytes().replace(b"\r\n", b"\n")).hexdigest() for n in ("output.py", "critic.py")}
    assert digest == {"output.py": "171d1812e526b1ea24a5aec236b42260bdaf17bf0895a53a40b49692e82a8b6b",
                      "critic.py": "e32650d7c4941f77b5de774186982febdff0b7c40420229f0720eff1b82e2c9c"}, digest


# ------------------------------------------------------------------ SIGN-47 T4 / SIGN-49: two more causes worth one retry
def _deposit_lease_pdf() -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO(); c = canvas.Canvas(buf)
    c.drawString(72, 750, "Monthly rent for the shop is Rs 18,000, due on the 5th of each month.")
    c.drawString(72, 726, "The security deposit is Rs 36,000, two months of rent.")
    c.showPage(); c.save()
    return buf.getvalue()


@pytest.fixture
def deposit_lease(db):
    from apps.billing.services import TokenService
    user = get_user_model().objects.create_user(email="def-cc-043-t4@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(user)
    api = APIClient(); api.force_authenticate(user=user)
    res = api.post("/v1/attachments", {"file": SimpleUploadedFile("lease.pdf", _deposit_lease_pdf(),
                                                                  content_type="application/pdf")}, format="multipart")
    assert res.status_code == 201, res.content
    return user, ConversationAttachment.objects.get(id=res.json()["id"])


def test_a_figure_the_documents_give_for_another_item_gets_one_retry(deposit_lease):
    """DEF-CC-025 (SIGN-49): the deposit's amount quoted as the rent is a figure problem the model can fix."""
    wrong = "**What the lease says**\n- The monthly rent for the shop is Rs 36,000 [1]."
    right = "**What the lease says**\n- The monthly rent for the shop is Rs 18,000, due on the 5th [1]."
    fake = SeqFake([wrong, right])
    events, saved = _run(deposit_lease, fake)
    assert _done(events)["status"] == "done" and _done(events)["retried"] is True
    assert ("fixing", "SALAAR is fixing figures that didn't match your documents…") in _steps(events)
    instruction = fake.streams[1][-1].text_content
    assert "state for a different item" in instruction and "Rs 36,000" in instruction
    assert saved == [right] and "rent for the shop is Rs 36,000" not in json.dumps([d for _, d in events], ensure_ascii=False)


def test_an_unreadable_table_gets_the_table_instruction_not_make_the_figures_agree():
    unreadable = SimpleNamespace(dimension="financial", severity="ERROR", issue="MALFORMED_JSON_TABLE",
                                 detail="Malformed JSON visual table block detected in model output.")
    text = retry.feedback(SimpleNamespace(), SimpleNamespace(passed=False, findings=[unreadable]), ["budget_arithmetic"])
    assert "could not be read" in text and "valid JSON only" in text
    assert "Make every budget figure agree" not in text and "Malformed JSON" not in text
    both = retry.feedback(SimpleNamespace(), SimpleNamespace(passed=False, findings=[unreadable, SimpleNamespace(
        dimension="financial", severity="ERROR", issue="BUDGET_SUM_RECONCILIATION", detail="Sum of budget lines (₹5,20,000)")]),
        ["budget_arithmetic"])
    assert "could not be read" in both and "Make every budget figure agree" in both and "₹5,20,000" in both

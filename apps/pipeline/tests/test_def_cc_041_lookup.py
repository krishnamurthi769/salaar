"""DEF-CC-041 (High): a simple document question got no answer at all.

Asked "What's my monthly rent?" about a lease that says Rs. 18,000 on page 2, the real model wrote a mini business
report (sections, a "monthly cost" total of Rs 20,500 that is in no source, advice, "Do this next"), because the
general answer template asks every substantial answer for that shape. The gate rightly blocked the whole answer,
so the founder saw no rent at all.

The fix (owner-approved, "Approve A, B and C", 2026-11-17), with the verification gate unchanged:
- Part A: a narrow question about an attached document gets the `lookup` answer shape: only the asked fact, from
  the document, with its page; no totals, advice, headings or visuals. An explicit depth chosen by the founder wins.
- Part B: a narrow lookup runs no specialists (the router already says `requires_agents=False`).
- Part C (frontend, tested in tests/browser/def_cc_041_block_title.e2e.mjs): the timeline names the real blocker.

Fake provider only: no paid calls.
"""
import io

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.billing.services import TokenService
from apps.conversations.models import Conversation, ConversationAttachment
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline.pipeline import ChatPipeline

LOOKUP_MARK = "Answer only the question asked, from the attached document."
OVERRIDE_MARK = "This overrides the general structure rules above."
DEEP_MARK = "Go deep."


# ------------------------------------------------------------------------------------------ Part A: the rule


@pytest.mark.parametrize("question", [
    "What's my monthly rent?",
    "When is the rent due?",
    "What is the security deposit?",
    "Kiraya kitna hai?",
])
def test_narrow_fact_questions_are_lookups(question):
    from apps.pipeline.lookup import is_narrow_lookup
    assert is_narrow_lookup(question) is True


@pytest.mark.parametrize("question", [
    "Should I sign this lease?",
    "Analyse this lease and tell me the risks",
    "Plan my first year using this lease",
    "What is the rent? When is it due?",                       # two questions
    "Analyis this and tell what is about?",                    # the owner's real question, misspelt (dev DB)
    "What does this lease say about rent, deposit, maintenance, notice, lock-in, renewal and the escalation clause?",
    "",
])
def test_broad_or_advice_questions_are_not_lookups(question):
    from apps.pipeline.lookup import is_narrow_lookup
    assert is_narrow_lookup(question) is False


# --------------------------------------------------------------------------------------- pipeline helpers


@pytest.fixture
def user(db):
    u = get_user_model().objects.create_user(email="def-cc-041@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(u)
    return u


@pytest.fixture
def client(user):
    api = APIClient()
    api.force_authenticate(user=user)
    return api


def _lease_pdf() -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 750, "Leave and licence agreement for Shop No. 14, Gandhi Bazaar.")
    c.showPage()
    c.drawString(72, 750, "The Licensee shall pay a monthly licence fee of Rs. 18,000 on or before the 5th day.")
    c.showPage()
    c.drawString(72, 750, "Society maintenance of Rs. 2,500 a month is paid by the Licensee to the society.")
    c.showPage()
    c.save()
    return buf.getvalue()


def _lease(client):
    res = client.post("/v1/attachments",
                      {"file": SimpleUploadedFile("lease.pdf", _lease_pdf(), content_type="application/pdf")},
                      format="multipart")
    assert res.status_code == 201, res.content
    return ConversationAttachment.objects.get(id=res.json()["id"])


class CountingRouter(ModelRouter):
    """The fake provider, with every prompt and every max_tokens kept."""

    def __init__(self):
        super().__init__(providers={"fake": FakeProvider()})
        self.prompts: list[str] = []
        self.max_tokens: list = []

    def _note(self, messages, kwargs):
        self.prompts.append("\n".join(m.text_content for m in messages))
        self.max_tokens.append(kwargs.get("max_tokens"))

    def complete(self, messages, **kwargs):
        self._note(messages, kwargs)
        return super().complete(messages, **kwargs)

    def stream(self, messages, **kwargs):
        self._note(messages, kwargs)
        return super().stream(messages, **kwargs)


class CountingOrchestrator:
    """Stands in for the agent workforce: counts runs, returns an empty result."""

    def __init__(self):
        self.runs = 0

    def run(self, **kwargs):
        self.runs += 1
        yield ("result", {"status": "done", "summary": "", "tokens_used": 0})


def _run(user, text, *, attachments=None, depth=None, agents=False):
    router = CountingRouter()
    orchestrator = CountingOrchestrator()
    conversation = Conversation.objects.create(user=user, title="DEF-CC-041")
    pipeline = ChatPipeline(router=router, verify_enabled=False, orchestrator=orchestrator, agents_enabled=agents)
    events = list(pipeline.run(text, owner=user, conversation=conversation, attachments=attachments or [],
                               depth=depth))
    return router, orchestrator, events


# ------------------------------------------------------------------------------------- Part A: the wiring


@pytest.mark.django_db
def test_a_narrow_document_question_gets_the_lookup_shape(client, user):
    router, _, _ = _run(user, "What's my monthly rent?", attachments=[_lease(client)])
    final = router.prompts[-1]
    assert LOOKUP_MARK in final
    assert OVERRIDE_MARK in final
    assert router.max_tokens[-1] == 400


@pytest.mark.django_db
def test_an_explicit_depth_always_wins(client, user):
    router, _, _ = _run(user, "What's my monthly rent?", attachments=[_lease(client)], depth="deep")
    final = router.prompts[-1]
    assert DEEP_MARK in final
    assert LOOKUP_MARK not in final


@pytest.mark.django_db
def test_a_broad_document_question_keeps_todays_shape(client, user):
    router, _, _ = _run(user, "Should I sign this lease?", attachments=[_lease(client)])
    assert LOOKUP_MARK not in router.prompts[-1]
    assert router.max_tokens[-1] != 400


@pytest.mark.django_db
def test_a_question_with_no_document_is_never_a_lookup(user):
    router, _, _ = _run(user, "What's my monthly rent?")
    assert all(LOOKUP_MARK not in p for p in router.prompts)


# ---------------------------------------------------------------------------- Part B: no specialists


@pytest.mark.django_db
def test_a_narrow_lookup_runs_no_specialists(client, user):
    _, orchestrator, events = _run(user, "What's my monthly rent?", attachments=[_lease(client)], agents=True)
    assert orchestrator.runs == 0
    done = [d for e, d in events if e == "done"][-1]
    assert done.get("agent_status") == "skipped"


@pytest.mark.django_db
def test_a_narrow_lookup_announces_no_specialists(client, user):
    """The plan event drives the timeline's "Coordinator selected the specialists" stage: it must not name one."""
    _, _, events = _run(user, "What's my monthly rent?", attachments=[_lease(client)], agents=True)
    plan = [d for e, d in events if e == "plan"][-1]
    assert plan["agents"] == []


@pytest.mark.django_db
def test_a_broad_document_question_still_runs_specialists(client, user):
    _, orchestrator, _ = _run(user, "Should I sign this lease?", attachments=[_lease(client)], agents=True)
    assert orchestrator.runs == 1


@pytest.mark.django_db
def test_an_explicit_depth_keeps_the_specialists(client, user):
    _, orchestrator, _ = _run(user, "What's my monthly rent?", attachments=[_lease(client)], depth="deep",
                              agents=True)
    assert orchestrator.runs == 1


def test_the_lookup_shape_is_a_real_depth():
    from apps.pipeline.planner import DEPTHS
    assert DEPTHS["lookup"]["max_tokens"] == 400
    assert LOOKUP_MARK in DEPTHS["lookup"]["directive"]
    assert settings.CHAT_DEFAULT_MAX_TOKENS != 400        # so the wiring test can tell them apart

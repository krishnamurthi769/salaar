"""DEF-CC-036 parts 3.1-3.3 (owner-approved 2026-11-18, SIGN-18): a request is sized before any paid call.

Before: `ChatPipeline.run` streamed the paid answer, THEN charged a per-request budget counted in WORDS of the main
reply only, and on overflow discarded the paid answer and stored the empty-answer text ("The model returned no answer.
If it is a reasoning model, raise CHAT_DEFAULT_MAX_TOKENS ..."). The owner's 16-page PDF failed every question that way.

Now: `CHAT_MAX_TOKENS_PER_REQUEST` (default 64,000, owner's choice) is a TOKEN limit across the whole request -
specialists and the main reply, each with its output cap. Two checkpoints, both before money is spent on the call they
guard: before the specialists run (estimated), and before the main reply (the specialists' recorded usage plus the
exact prompt). Over the limit: no model call, a `request_too_large` error, and that text stored. A paid answer is never
discarded. Runs offline (the fake model); nothing here is paid.
"""
from __future__ import annotations

import io
import random
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.billing.models import TokenLedger
from apps.billing.services import TokenService
from apps.conversations.models import Conversation, ConversationAttachment, Message
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.llm.usage import estimate_tokens
from apps.pipeline.pipeline import ChatPipeline

pytestmark = pytest.mark.django_db

TEAM = ["retrieval", "analysis", "strategy", "marketing", "legal", "operations", "product"]
QUESTION = "Analyse the risks in this lease and tell me what to negotiate before signing"
TOO_LARGE = "This request is too large to answer in one go"
EMPTY_ANSWER_TEXT = "The model returned no answer"
_WORDS = ("rent licence deposit maintenance clause tenant landlord payment month notice period renewal escalation "
          "termination premises society electricity water charges stamp duty registration lock-in agreement party "
          "shall pay amount rupees date annual increase percent security refundable interest default").split()


class Router(ModelRouter):
    """The fake provider, counting the specialists' calls (`complete`) and the main reply (`stream`) apart."""

    def __init__(self, provider=None):
        super().__init__(providers={"fake": provider or FakeProvider()})
        self.completes = 0
        self.streams = 0
        self.prompts: list[str] = []
        self.caps: list = []

    def complete(self, messages, **kwargs):
        self.completes += 1
        self.prompts.append("\n".join(m.text_content for m in messages))
        self.caps.append(kwargs.get("max_tokens"))
        return super().complete(messages, **kwargs)

    def stream(self, messages, **kwargs):
        self.streams += 1
        self.prompts.append("\n".join(m.text_content for m in messages))
        self.caps.append(kwargs.get("max_tokens"))
        return super().stream(messages, **kwargs)


class EmptyProvider(FakeProvider):
    """Answers with nothing, as a reasoning model that spent its budget thinking does."""

    def stream(self, messages, **kwargs):
        return iter(())


def _pdf(pages: int) -> bytes:
    from reportlab.pdfgen import canvas

    rnd = random.Random(pages)
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for _ in range(pages):
        words = [rnd.choice(_WORDS) for _ in range(310)]
        y = 800
        for i in range(0, len(words), 12):
            c.drawString(40, y, " ".join(words[i:i + 12]) + ".")
            y -= 14
        c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture
def user(db):
    u = get_user_model().objects.create_user(email="def-cc-036@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(u)
    return u


def _document(user, pages=16):
    api = APIClient()
    api.force_authenticate(user=user)
    res = api.post("/v1/attachments", {"file": SimpleUploadedFile("lease.pdf", _pdf(pages),
                                                                  content_type="application/pdf")}, format="multipart")
    assert res.status_code == 201, res.content[:300]
    return ConversationAttachment.objects.get(id=res.json()["id"])


def _run(user, text=QUESTION, *, attachments=(), team=None, router=None, agents=True):
    router = router or Router()
    conversation = Conversation.objects.create(user=user, title="DEF-CC-036")
    pipeline = ChatPipeline(router=router, verify_enabled=False, agents_enabled=agents)
    events = list(pipeline.run(text, owner=user, conversation=conversation, attachments=list(attachments),
                               only_agents=team))
    return router, events, conversation


def _errors(events):
    return [d for e, d in events if e == "error"]


def _done(events):
    return [d for e, d in events if e == "done"][-1]


def _usage_rows(user):
    return TokenLedger.objects.filter(user=user, reason=TokenLedger.Reason.USAGE).count()


def _stored(conversation):
    return Message.objects.filter(conversation=conversation, role="assistant").order_by("seq").last().content


# --------------------------------------------------------------------------- 3.1 checkpoint 1: before any paid call
def test_an_oversized_request_is_refused_before_any_model_call(settings, user):
    """The owner's case: a request over the limit costs nothing and says why."""
    settings.CHAT_MAX_TOKENS_PER_REQUEST = 5_000
    router, events, conversation = _run(user, attachments=[_document(user)], team=TEAM[:1])

    assert router.completes == 0 and router.streams == 0, "a model was called for a request over the limit"
    error = next(d for d in _errors(events) if d["code"] == "request_too_large")
    assert error["message"].startswith(TOO_LARGE) and error["retryable"] is False
    assert error["limit_tokens"] == 5_000 and error["needed_tokens"] > 5_000
    assert _done(events)["status"] == "failed"
    assert _usage_rows(user) == 0
    # 3.2: the refusal stores its own text, never the empty-answer text
    assert _stored(conversation) == error["message"]
    assert EMPTY_ANSWER_TEXT not in _stored(conversation)


def test_the_specialists_output_caps_count(settings, user):
    """Seven specialists, no document: ~5,100 tokens of input, but ~24,700 with each one's output cap. Counting the
    caps up front is what keeps a request from being stopped after the specialists have been paid."""
    settings.CHAT_MAX_TOKENS_PER_REQUEST = 20_000
    router, events, _conv = _run(user, team=TEAM)
    assert router.completes == 0 and router.streams == 0
    assert [d["code"] for d in _errors(events)] == ["request_too_large"]


# --------------------------------------------------------------------------- 3.1 checkpoint 2: before the main reply
def test_checkpoint_two_stops_before_the_main_reply(settings, user, monkeypatch):
    """If the specialists' real usage pushes the request over, the main reply is never called."""
    import apps.pipeline.pipeline as pipeline_module

    monkeypatch.setattr(pipeline_module, "_estimate_request_tokens", lambda **kwargs: 0)   # let checkpoint 1 pass
    settings.CHAT_MAX_TOKENS_PER_REQUEST = 10_000
    router, events, conversation = _run(user, attachments=[_document(user)], team=TEAM)

    assert router.completes > 0, "precondition: the specialists ran"
    assert router.streams == 0, "the main reply was called over the limit"
    error = next(d for d in _errors(events) if d["code"] == "request_too_large")
    assert _stored(conversation) == error["message"]


# --------------------------------------------------------------------------- within the limit: answered, never discarded
def test_a_16_page_document_with_one_specialist_is_answered_at_the_default(settings, user):
    settings.CHAT_MAX_TOKENS_PER_REQUEST = 64_000
    router, events, conversation = _run(user, attachments=[_document(user)], team=TEAM[:1])
    assert not _errors(events), _errors(events)
    assert router.streams == 1
    assert _done(events)["status"] == "done"
    assert not _stored(conversation).startswith(TOO_LARGE)


def test_a_full_team_with_a_16_page_document_fits_the_default(settings, user):
    """The owner chose 64,000 so that a full team with a document is answered (measured ~48,100 with caps)."""
    settings.CHAT_MAX_TOKENS_PER_REQUEST = 64_000
    router, events, _conv = _run(user, attachments=[_document(user)], team=TEAM)
    assert not _errors(events), _errors(events)
    assert router.streams == 1 and router.completes == len(TEAM)


def test_a_paid_answer_is_never_discarded(settings, user):
    """The old after-the-call guard is gone: an answer that was generated is delivered, whatever its size."""
    settings.CHAT_MAX_TOKENS_PER_REQUEST = 64_000
    router, events, _conv = _run(user, attachments=[_document(user)], team=TEAM[:1])
    assert router.streams == 1
    assert not [d for d in _errors(events) if d["code"] in ("budget_exceeded", "request_too_large")]


# --------------------------------------------------------------------------- 3.3 tokens, not words
def test_the_limit_counts_tokens_not_words(settings, user):
    """A Hindi request whose WORD count fits but whose token count (Devanagari ratio) does not is refused up front."""
    hindi = " ".join(["किराया", "अनुबंध", "जमा", "रखरखाव", "भुगतान", "महीना", "नोटिस", "नवीनीकरण"] * 40)
    question = f"कृपया इस अनुबंध के जोखिम बताइए: {hindi}"
    settings.CHAT_MAX_TOKENS_PER_REQUEST = 10 ** 9
    # no specialists: this test is about how the main reply is counted
    probe, _events, _conv = _run(user, question, agents=False)
    prompt, cap = probe.prompts[-1], probe.caps[-1]
    tokens, words = estimate_tokens(prompt), len(prompt.split())
    assert tokens > words + 50, "precondition: the prompt has clearly more tokens than words"

    settings.CHAT_MAX_TOKENS_PER_REQUEST = tokens + cap - 1        # words + cap would fit; tokens + cap do not
    router, events, _conv = _run(user, question, agents=False)
    assert router.streams == 0 and router.completes == 0
    assert [d["code"] for d in _errors(events)] == ["request_too_large"]


def test_no_word_counting_remains_in_the_pipeline():
    source = (Path(__file__).resolve().parents[1] / "pipeline.py").read_text(encoding="utf-8")
    assert "text_content.split()" not in source
    assert "Budget(" not in source and "budget.charge" not in source


def test_the_default_limit_is_64000_tokens():
    source = (Path(__file__).resolve().parents[3] / "config" / "settings" / "base.py").read_text(encoding="utf-8")
    assert 'CHAT_MAX_TOKENS_PER_REQUEST = env.int("CHAT_MAX_TOKENS_PER_REQUEST", default=64000)' in source


# --------------------------------------------------------------------------- 3.2 the empty-answer path keeps its text
def test_the_empty_answer_path_keeps_its_own_text(settings, user):
    settings.CHAT_MAX_TOKENS_PER_REQUEST = 64_000
    router, events, conversation = _run(user, "Analyse the market for a food delivery startup in Hyderabad with a 5 "
                                              "lakh budget and give me a 90 day plan", team=[],
                                        router=Router(EmptyProvider()))
    assert [d["code"] for d in _errors(events)] == ["empty_completion"]
    assert _stored(conversation).startswith(EMPTY_ANSWER_TEXT)

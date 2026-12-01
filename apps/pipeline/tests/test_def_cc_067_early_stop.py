"""DEF-CC-067 (SIGN-49, found in Phase C QA 2026-12-01): Stop before the answer is being written leaves a record.

In the real-browser QA run, Stop pressed while the specialists were still working saved nothing: after a reload the
question stood alone. The writing-phase Stop already saved "Stopped by you"; now a Stop at any point does, once, and only
when the question has no reply yet. Fake model only.
"""
import pytest
from django.contrib.auth import get_user_model

from apps.agents.services import ensure_default_agents
from apps.conversations.models import Conversation
from apps.llm.providers.fake import FakeProvider
from apps.llm.router import ModelRouter
from apps.pipeline.pipeline import ChatPipeline

PLAN_QUESTION = ("Give me a 90 day launch plan for a biryani cloud kitchen in Hyderabad with a 5 lakh budget, "
                 "delivery only")
STOPPED = "[GENERATION INTERRUPTED - EXECUTION stopped]: Stopped by you."


@pytest.fixture
def founder(db):
    from apps.billing.services import TokenService
    user = get_user_model().objects.create_user(email="def-cc-067@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(user)
    ensure_default_agents(user)
    return user


def _replies(conversation):
    return list(conversation.messages.filter(role="assistant").values_list("content", flat=True))


def test_stop_while_the_specialists_work_saves_the_note(founder):
    conversation = Conversation.objects.create(user=founder, title="t")
    run = ChatPipeline(router=ModelRouter(providers={"fake": FakeProvider()}), agents_enabled=True) \
        .run(PLAN_QUESTION, owner=founder, conversation=conversation, skip_clarify=True)
    for event, _data in run:
        if event == "step":                                    # the specialists have started; nothing written yet
            break
    run.close()
    assert _replies(conversation) == [STOPPED]


def test_stop_while_the_answer_is_written_saves_exactly_one_note(founder, settings):
    settings.CHAT_PROGRESS_INTERVAL_SECONDS = 0
    conversation = Conversation.objects.create(user=founder, title="t")
    run = ChatPipeline(router=ModelRouter(providers={"fake": FakeProvider()}), agents_enabled=False) \
        .run("What is a cloud kitchen?", owner=founder, conversation=conversation, skip_clarify=True)
    for event, data in run:
        if event == "lifecycle" and data.get("step") == "writing":
            break
    run.close()
    replies = _replies(conversation)
    assert len(replies) == 1 and replies[0].endswith("Stopped by you.")        # the writing-phase note, not a second


def test_a_finished_answer_gets_no_note(founder):
    conversation = Conversation.objects.create(user=founder, title="t")
    list(ChatPipeline(router=ModelRouter(providers={"fake": FakeProvider()}), agents_enabled=False)
         .run("What is a cloud kitchen?", owner=founder, conversation=conversation, skip_clarify=True))
    assert not any("Stopped by you" in r for r in _replies(conversation))

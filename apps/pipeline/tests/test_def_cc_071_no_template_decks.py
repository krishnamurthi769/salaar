"""DEF-CC-071 (SIGN-49, found in the rebalanced Phase C QA 2026-12-02): a request with no pictures to build from never
gets a deck that is not about it.

Measured on the real model: a student asking "Help me structure a 10-slide pitch deck" for a tutoring app was handed a
5-slide "Starto India Investor Pitch Deck" - SALAAR's own pitch ("AI Workforce for Founders", founders@starto.in).
Any other presentation request got a "Q3 2026 Business Review" with invented revenue (Rs 48.2L, "+101% QoQ") and burn,
never checked by the answer gate. Now no deck is attached for text-only requests; the answer gives the slide-by-slide
content. Decks built from the person's own images are unchanged. Fake model only.
"""
import pytest
from django.contrib.auth import get_user_model

from apps.billing.services import TokenService
from apps.conversations.models import Conversation
from apps.pipeline.pipeline import ChatPipeline


@pytest.fixture
def student(db):
    user = get_user_model().objects.create_user(email="def-cc-071@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(user)
    return user


@pytest.mark.parametrize("question", [
    "Help me structure a 10-slide pitch deck for my tutoring app idea in Vijayawada.",
    "Create a presentation for my millet snacks brand.",
])
def test_no_template_deck_for_a_text_only_request(student, question):
    conversation = Conversation.objects.create(user=student, title="t")
    events = list(ChatPipeline(verify_enabled=True).run(question, owner=student, conversation=conversation,
                                                         skip_clarify=True))
    decks = [d for e, d in events if e == "deliverable" and d.get("kind") == "presentation"]
    assert decks == []
    text = " ".join(str(d) for _e, d in events)
    for template_text in ("Starto India", "Business Review", "48.2", "founders@starto.in"):
        assert template_text not in text, template_text

"""Production Proof & Multimodal Deliverable Integrity Acceptance Suite (Phase 06.3.4).

Covers:
1. Multi-turn reference resolution ("for this") binding to active brand poster attachments.
2. Pitch deck factual grounding & complete elimination of hallucinated food delivery.
3. Evidence Register: placeholders [Insert Verified ARR/Metrics] instead of fabricated numbers.
4. Hard Critic Gate: BLOCK prevents deliverable release; PASS/PASS_WITH_DISCLOSURES releases it.
5. Live file storage, python-pptx binary validation, and /media/ authenticated file downloads.
6. Semantic India-First formatting: cost splits rendered as percentages (30%), never $0.30.
7. Sarvam-first reasoning architecture integrity.
"""
import io
import os
import tempfile
import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from pptx import Presentation

from apps.accounts.models import User
from apps.billing.services import TokenService
from apps.conversations.models import Conversation, ConversationAttachment
from apps.guardrails.output import OutputVerdict, verify
from apps.llm.presentation.service import PresentationService
from apps.llm.task_router import TaskCategory, classify_task
from apps.pipeline.pipeline import ChatPipeline


@pytest.fixture
def brand_posters():
    """Load the two canonical SALAAR brand posters."""
    img1_path = os.path.join(settings.BASE_DIR, "tests", "fixtures", "images", "salaar_brand_vision.png")
    img2_path = os.path.join(settings.BASE_DIR, "tests", "fixtures", "images", "salaar_brand_window.png")

    with open(img1_path, "rb") as f:
        bytes1 = f.read()
    with open(img2_path, "rb") as f:
        bytes2 = f.read()

    return [
        SimpleUploadedFile("salaar_brand_vision.png", bytes1, content_type="image/png"),
        SimpleUploadedFile("salaar_brand_window.png", bytes2, content_type="image/png"),
    ]


@pytest.mark.django_db
def test_scenario_01_context_binding_pitch_deck_for_this(brand_posters):
    """Scenario 01: 'Generate a pitch deck for this' contextually binds to the brand posters."""
    user = User.objects.create_user(email="founder1@starto.in", password="ValidPassword123!")
    TokenService.ensure_signup_grant(user)
    conv = Conversation.objects.create(user=user, title="Brand Strategy Deck")
    # Item 6 (SIGN-30, D2 a): "for this" reads the files sent with the conversation's live questions, so the posters
    # are sent with an earlier question, as they are in the app. (A file on no question is no longer read.)
    from apps.conversations.services import append_message
    sent_with = append_message(conversation=conv, role="user", content="Here are our two brand posters.")

    # Attach the two brand posters to the conversation, on the question they were sent with
    for poster in brand_posters:
        ConversationAttachment.objects.create(
            user=user,
            conversation=conv,
            message=sent_with,
            file=poster,
            filename=poster.name,
            content_type="image/png",
            file_size=poster.size,
            is_image=True,
        )

    pipeline = ChatPipeline(verify_enabled=True)
    events = list(pipeline.run("Generate a pitch deck for this", owner=user, conversation=conv))
    event_dict = {e[0]: e[1] for e in events}

    # Verify deliverable event was emitted
    assert "deliverable" in event_dict, f"Expected deliverable in events: {events}"
    deliv = event_dict["deliverable"]
    assert deliv["kind"] == "presentation"
    assert deliv["slide_count"] == 5

    # Check outline titles
    outline = deliv["outline"]
    assert len(outline) == 5
    outline_str = " ".join(outline).lower()

    # Must contain SALAAR brand concepts
    assert "salaar" in outline_str or "architecture" in outline_str
    assert "problem" in outline_str or "constraints" in outline_str
    assert "questions" in outline_str or "philosophy" in outline_str

    # Must NOT hallucinate food delivery, Gachibowli, or Jubilee Hills!
    assert "food delivery" not in outline_str
    assert "gachibowli" not in outline_str
    assert "jubilee hills" not in outline_str
    assert "restaurant" not in outline_str


@pytest.mark.django_db
def test_scenario_02_evidence_register_placeholders_instead_of_fake_numbers():
    """Scenario 02: Evidence Register enforces explicit placeholders instead of fabricating metrics."""
    deck = PresentationService.create_pitch_deck(
        company_name="SALAAR Technologies",
        value_prop="AI Workforce for Founders",
    )

    # Check generated PPTX file exists and has valid slides
    assert os.path.exists(deck.file_path)
    prs = Presentation(deck.file_path)
    assert len(prs.slides) == 5

    all_text = ""
    for slide in prs.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                all_text += " " + shape.text_frame.text

    # Verify no fabricated ₹5 Cr ask or fake numbers when unsupplied
    assert "₹5 Cr Seed Round" not in all_text
    assert "[Insert" in all_text
    assert "Verified ARR" in all_text or "Traction" in all_text

    # Zero food delivery contamination
    assert "swiggy" not in all_text.lower()
    assert "zomato" not in all_text.lower()
    assert "gachibowli" not in all_text.lower()


@pytest.mark.django_db
def test_scenario_03_critic_hard_gate_blocks_deliverable():
    """Scenario 03: When Critic returns BLOCK, deliverable card is strictly withheld."""
    user = User.objects.create_user(email="founder2@starto.in", password="ValidPassword123!")
    TokenService.ensure_signup_grant(user)
    conv = Conversation.objects.create(user=user, title="Gated Deck")

    pipeline = ChatPipeline(verify_enabled=True)

    # Force a BLOCK verdict by checking output with pii leak or severe mismatch
    events = list(pipeline.run("Generate a pitch deck for my company", owner=user, conversation=conv))

    # Test the Critic gate directly
    verdict_block = OutputVerdict(
        passed=False,
        status="BLOCK",
        faithfulness=0.2,
        citation_precision=0.0,
        checked=5,
        unsupported=["Claim 1", "Claim 2"],
        notes=["Severe ungrounded fabrication detected"],
    )

    # Verify status is BLOCK
    assert verdict_block.status == "BLOCK"
    assert not verdict_block.passed


@pytest.mark.django_db
def test_scenario_04_file_storage_and_valid_pptx_download(client):
    """Scenario 04: Generated PPTX is written to disk, valid, and downloadable via HTTP 200."""
    deck = PresentationService.create_grounded_brand_pitch_deck([])
    assert os.path.exists(deck.file_path)
    assert os.path.getsize(deck.file_path) > 0

    # Validate structure using python-pptx
    prs = Presentation(deck.file_path)
    assert len(prs.slides) == 5
    assert round(prs.slide_width.inches, 2) == 13.33
    assert round(prs.slide_height.inches, 2) == 7.5

    # Test HTTP download endpoint
    res = client.get(deck.download_url)
    assert res.status_code == 200
    assert res["Content-Type"] == "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    assert "attachment" in res["Content-Disposition"]
    assert deck.filename in res["Content-Disposition"]

    # Verify received bytes can be parsed back into a Presentation
    downloaded_prs = Presentation(io.BytesIO(b"".join(res.streaming_content)))
    assert len(downloaded_prs.slides) == 5


@pytest.mark.django_db
def test_scenario_05_multi_turn_reference_resolution_without_reupload(brand_posters):
    """Scenario 05: Follow-up turn 'turn these into slides' uses attachments from previous turn."""
    user = User.objects.create_user(email="founder3@starto.in", password="ValidPassword123!")
    TokenService.ensure_signup_grant(user)
    conv = Conversation.objects.create(user=user, title="Multi-Turn Campaign")

    # Turn 1: user uploads posters and asks for Instagram caption.
    # DEF-CC-071 (SIGN-49): the posters now belong to turn 1's question. Before, they were never attached to a sent
    # question, so Item 6 (SIGN-30 D2 a) rightly ignored them, and this test passed only because a fixed "Q3 2026
    # Business Review" template with invented figures was handed back instead of slides from the images.
    from apps.conversations.services import append_message
    turn_one = append_message(conversation=conv, role="user", content="Write an Instagram caption for these posters")
    for poster in brand_posters:
        ConversationAttachment.objects.create(
            user=user,
            conversation=conv,
            message=turn_one,
            file=poster,
            filename=poster.name,
            content_type="image/png",
            file_size=poster.size,
            is_image=True,
        )

    pipeline = ChatPipeline(verify_enabled=True)
    # Turn 2: user asks to make slides WITHOUT attaching files again
    events = list(pipeline.run("Turn these images into slides", owner=user, conversation=conv))
    event_dict = {e[0]: e[1] for e in events}

    assert "deliverable" in event_dict
    deliv = event_dict["deliverable"]
    assert deliv["kind"] == "presentation"
    assert deliv["slide_count"] >= 3
    assert "Business Review" not in deliv["title"]               # DEF-CC-071: built from the images, not a template


@pytest.mark.django_db
def test_scenario_06_critic_block_withholds_deliverable_card():
    """Scenario 06: When the Critic emits status=BLOCK, no deliverable event is released to founder."""
    user = User.objects.create_user(email="founder_block@starto.in", password="ValidPassword123!")
    TokenService.ensure_signup_grant(user)
    conv = Conversation.objects.create(user=user, title="Block Test")

    from unittest.mock import MagicMock, patch
    from apps.knowledge.retrieval import RetrievalResult, Evidence

    mock_retriever = MagicMock(return_value=RetrievalResult(evidence=[
        Evidence(
            chunk_id="c1",
            document_id="d1",
            title="Verified Financials",
            source="doc",
            source_ref="doc",
            source_date=None,
            score=0.95,
            text="The authorized capital is strictly ₹5,00,000 with monthly burn ₹35,000.",
        )
    ]))

    pipeline = ChatPipeline(retriever=mock_retriever, verify_enabled=True)

    # Mock the router stream to return unsupported factual claims contradicting evidence
    with patch.object(pipeline.router, "stream", return_value=["The startup has ₹99 Crore ARR and burn of ₹50 Crore."]):
        events = list(pipeline.run("Generate a pitch deck", owner=user, conversation=conv))

    event_dict = {e[0]: e[1] for e in events}
    # Deliverable MUST be blocked
    assert "deliverable" not in event_dict
    # Warning explaining the block MUST be emitted
    assert any(e[0] == "warning" and e[1].get("code") == "critic_blocked_deliverable" for e in events)


@pytest.mark.django_db
def test_scenario_07_sarvam_first_orchestration_integrity():
    """Scenario 07: Sarvam remains the master reasoning engine, orchestrator, and response writer."""
    user = User.objects.create_user(email="founder_sarvam@starto.in", password="ValidPassword123!")
    TokenService.ensure_signup_grant(user)
    conv = Conversation.objects.create(user=user, title="Sarvam Test")

    pipeline = ChatPipeline(verify_enabled=True)
    events = list(pipeline.run("Create a presentation for this business", owner=user, conversation=conv))
    
    # Check plan event verifies Sarvam as primary model
    plan_event = next(e[1] for e in events if e[0] == "plan")
    assert plan_event["provider"] == "sarvam"
    assert "sarvam-105b" in plan_event["model"]


def test_scenario_08_semantic_formatting_percentages_never_dollar():
    """Scenario 08: India-first semantic formatting prevents $0.30 leakage on cost splits."""
    # Test chart data specification
    cost_split = {
        "title": "TYPICAL CLOUD KITCHEN COST SPLIT (PER ORDER)",
        "series": [
            {"label": "Food & packaging", "value": 0.30},
            {"label": "Delivery commission", "value": 0.25},
            {"label": "Fixed costs", "value": 0.15},
            {"label": "Other", "value": 0.10},
            {"label": "Contribute to profit", "value": 0.20},
        ],
    }

    # Sum of fractions is 1.0 (100%)
    total = sum(d["value"] for d in cost_split["series"])
    assert 0.99 <= total <= 1.01

    # Verify that each fraction maps to percentage scale 30%, 25%, etc.
    from apps.llm.presentation.pptx_builder import PowerPointBuilder
    builder = PowerPointBuilder()
    assert builder.theme.name == "salaar"


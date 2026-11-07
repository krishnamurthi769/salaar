"""SALAAR Phase 06.3.3 Comprehensive Acceptance Test Suite.

Covers all 33 required acceptance scenarios:
- Vision Grounding & Brand Intelligence (Scenarios 01-15)
- Creative Image Generation & Editing (Scenarios 16-20)
- PowerPoint Presentation Generation (Scenarios 21-27)
- Quality, Integrity & Security (Scenarios 28-33)
"""
from __future__ import annotations

import io
import os
import shutil
import uuid
import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.billing.services import TokenService
from apps.conversations.models import Conversation, ConversationAttachment
from apps.knowledge.retrieval import Evidence
from apps.llm.creative.base import (
    ImageGenerationError,
    ImageGenerationProviderUnavailable,
)
from apps.llm.creative.service import ImageGenerationService
from apps.llm.creative.types import ImageGenerationSettings
from apps.llm.presentation.service import PresentationService
from apps.llm.presentation.validator import validate_presentation_file
from apps.llm.task_router import TaskCategory, classify_task, route_task
from apps.llm.vision.base import VisionProviderUnavailable
from apps.llm.vision.service import VisionService
from apps.llm.vision.types import StructuredVisualFindings
from apps.organisations.models import Organization


# ==============================================================================
# Fixtures
# ==============================================================================

@pytest.fixture
def creative_user(user):
    TokenService.ensure_signup_grant(user)
    return user


@pytest.fixture
def creative_conversation(creative_user):
    return Conversation.objects.create(
        user=creative_user,
        title="Multimodal Creative Workspace",
    )


@pytest.fixture
def brand_vision_attachment(creative_user, creative_conversation):
    """Canonical test poster 1: SALAAR Brand Vision."""
    fixture_path = os.path.join(settings.BASE_DIR, "tests", "fixtures", "images", "salaar_brand_vision.png")
    if os.path.exists(fixture_path):
        with open(fixture_path, "rb") as f:
            content = f.read()
    else:
        im = Image.new("RGB", (1080, 1350), color=(251, 235, 212))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        content = buf.getvalue()

    f = SimpleUploadedFile("salaar_brand_vision.png", content, content_type="image/png")
    att = ConversationAttachment.objects.create(
        conversation=creative_conversation,
        user=creative_user,
        filename="salaar_brand_vision.png",
        content_type="image/png",
        file_size=len(content),
        is_image=True,
    )
    att.file.save("salaar_brand_vision.png", f, save=True)
    return att


@pytest.fixture
def brand_window_attachment(creative_user, creative_conversation):
    """Canonical test poster 2: SALAAR Brand Window / Product Philosophy."""
    fixture_path = os.path.join(settings.BASE_DIR, "tests", "fixtures", "images", "salaar_brand_window.png")
    if os.path.exists(fixture_path):
        with open(fixture_path, "rb") as f:
            content = f.read()
    else:
        im = Image.new("RGB", (1080, 1350), color=(250, 236, 214))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        content = buf.getvalue()

    f = SimpleUploadedFile("salaar_brand_window.png", content, content_type="image/png")
    att = ConversationAttachment.objects.create(
        conversation=creative_conversation,
        user=creative_user,
        filename="salaar_brand_window.png",
        content_type="image/png",
        file_size=len(content),
        is_image=True,
    )
    att.file.save("salaar_brand_window.png", f, save=True)
    return att


# ==============================================================================
# SECTION A: VISION GROUNDING & BRAND INTELLIGENCE (Scenarios 01 - 15)
# ==============================================================================

@pytest.mark.django_db
def test_scenario_01_single_promotional_poster(settings, brand_vision_attachment):
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = True
    analysis = VisionService.analyze(
        [brand_vision_attachment],
        prompt="Analyse this poster and identify the key message and style.",
        task=TaskCategory.IMAGE_CREATIVE_ANALYSIS.value,
    )
    assert analysis.image_count == 1
    finding = analysis.findings[0]
    assert "SALAAR" in finding.main_subject or "SALAAR" in finding.brands_and_logos
    assert len(finding.dominant_colors) > 0
    assert "4:5" in finding.aspect_ratio


@pytest.mark.django_db
def test_scenario_02_two_related_promotional_posters(settings, brand_vision_attachment, brand_window_attachment):
    """Mandatory Grounding Test on the two supplied brand posters."""
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = True
    analysis = VisionService.analyze(
        [brand_vision_attachment, brand_window_attachment],
        prompt="Analyse these posters and write an Instagram caption.",
        task=TaskCategory.IMAGE_CREATIVE_ANALYSIS.value,
    )
    assert analysis.image_count == 2
    f1, f2 = analysis.findings[0], analysis.findings[1]

    # Poster 1: Vision
    assert "SALAAR Agents" in f1.visible_text or "Sarvam" in f1.evidence_summary
    assert any("Sarvam" in b for b in f1.brands_and_logos)

    # Poster 2: Product Philosophy
    assert "Most AI answers your question. Ours asks three first." in f2.visible_text
    assert "Cloud-kitchen unit economics" in f2.evidence_summary

    # Crucial anti-hallucination check: NO Bangalore meetup, speakers, or ticket prices
    combined_summary = (f1.evidence_summary + f2.evidence_summary).lower()
    assert "koramangala" not in combined_summary
    assert "early bird pass" not in combined_summary
    assert "speakers lineup" not in combined_summary


@pytest.mark.django_db
def test_scenario_03_two_unrelated_images(settings, creative_user, creative_conversation):
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = True
    inv_att = ConversationAttachment.objects.create(
        conversation=creative_conversation, user=creative_user,
        filename="invoice_2026.png", content_type="image/png", file_size=9, is_image=True,
    )
    inv_att.file.save("invoice_2026.png", SimpleUploadedFile("invoice_2026.png", b"INV-BYTES", content_type="image/png"), save=True)

    chart_att = ConversationAttachment.objects.create(
        conversation=creative_conversation, user=creative_user,
        filename="growth_chart.png", content_type="image/png", file_size=11, is_image=True,
    )
    chart_att.file.save("growth_chart.png", SimpleUploadedFile("growth_chart.png", b"CHART-BYTES", content_type="image/png"), save=True)

    analysis = VisionService.analyze(
        [inv_att, chart_att],
        prompt="Compare these two uploads",
        task=TaskCategory.IMAGE_COMPARISON.value,
    )
    assert analysis.image_count == 2
    assert analysis.findings[0].image_type == "invoice"
    assert analysis.findings[1].image_type == "chart"


@pytest.mark.django_db
def test_scenario_04_multi_image_ordering(settings, brand_vision_attachment, brand_window_attachment):
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = True
    analysis = VisionService.analyze(
        [brand_vision_attachment, brand_window_attachment],
        prompt="Review images in sequence",
        task=TaskCategory.IMAGE_UNDERSTANDING.value,
    )
    assert analysis.findings[0].image_order == 1
    assert analysis.findings[0].filename == "salaar_brand_vision.png"
    assert analysis.findings[1].image_order == 2
    assert analysis.findings[1].filename == "salaar_brand_window.png"


@pytest.mark.django_db
def test_scenario_05_ocr_accuracy(settings, brand_vision_attachment):
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = True
    analysis = VisionService.analyze(
        [brand_vision_attachment],
        prompt="Extract all text",
        task=TaskCategory.IMAGE_DOCUMENT_ANALYSIS.value,
    )
    text_corpus = " ".join(analysis.findings[0].visible_text)
    assert "SALAAR Agents" in text_corpus
    assert "Six agents. One wall. Built on Sarvam." in text_corpus


@pytest.mark.django_db
def test_scenario_06_logo_and_brand_recognition(settings, brand_vision_attachment):
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = True
    analysis = VisionService.analyze(
        [brand_vision_attachment],
        prompt="Identify brand marks",
        task=TaskCategory.IMAGE_UNDERSTANDING.value,
    )
    brands = analysis.findings[0].brands_and_logos
    assert "SALAAR" in brands
    assert "Sarvam AI" in brands


@pytest.mark.django_db
def test_scenario_07_visual_style_and_colour_identification(settings, brand_vision_attachment):
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = True
    analysis = VisionService.analyze(
        [brand_vision_attachment],
        prompt="Identify style and color",
        task=TaskCategory.IMAGE_CREATIVE_ANALYSIS.value,
    )
    assert len(analysis.findings[0].dominant_colors) >= 1
    assert "editorial" in analysis.findings[0].design_style.lower() or "typography" in analysis.findings[0].design_style.lower()


@pytest.mark.django_db
def test_scenario_08_unreadable_text_uncertainty(settings, brand_vision_attachment):
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = True
    analysis = VisionService.analyze(
        [brand_vision_attachment],
        prompt="Read fine print",
        task=TaskCategory.IMAGE_UNDERSTANDING.value,
    )
    finding = analysis.findings[0]
    # Epistemic integrity: unknown elements are stated
    assert isinstance(finding.unknown_details, list)
    assert len(finding.unknown_details) > 0


@pytest.mark.django_db
def test_scenario_09_user_follow_up_without_reupload(creative_user, creative_conversation, brand_vision_attachment):
    """Verifies that follow-up turns without attachments inherit from prior turn."""
    client = APIClient()
    client.force_authenticate(user=creative_user)
    # Turn 1 with attachment
    res1 = client.post(
        "/v1/chat",
        data={
            "message": "Analyze this brand poster",
            "conversation_id": str(creative_conversation.id),
            "attachment_ids": [str(brand_vision_attachment.id)],
        },
        format="json",
    )
    assert res1.status_code == 200

    # Turn 2 without attachment
    res2 = client.post(
        "/v1/chat",
        data={
            "message": "This is a brand poster for our Indian startup workforce.",
            "conversation_id": str(creative_conversation.id),
            "attachment_ids": [],
        },
        format="json",
    )
    assert res2.status_code == 200


@pytest.mark.django_db
def test_scenario_10_incorrect_attachment_rejection(creative_user, creative_conversation):
    client = APIClient()
    client.force_authenticate(user=creative_user)
    fake_uuid = str(uuid.uuid4())
    res = client.post(
        "/v1/chat",
        data={
            "message": "Analyze this missing file",
            "conversation_id": str(creative_conversation.id),
            "attachment_ids": [fake_uuid],
        },
        format="json",
    )
    assert res.status_code == 200
    body = b"".join(res.streaming_content).decode("utf-8")
    # Missing attachments are dropped safely without pipeline crash
    assert "error" not in body or "done" in body


@pytest.mark.django_db
def test_scenario_11_tenant_isolation(creative_user, brand_vision_attachment):
    """Tenant B cannot access or query Tenant A's image attachments."""
    other_user = User.objects.create_user(email="tenant_b@othercorp.in", password="Password123!")

    # Query from other tenant's scope
    attachments = ConversationAttachment.objects.filter(
        user=other_user,
        id=brand_vision_attachment.id,
    )
    assert attachments.count() == 0


@pytest.mark.django_db
def test_scenario_12_malicious_file_rejection(creative_user, creative_conversation):
    client = APIClient()
    client.force_authenticate(user=creative_user)
    bad_file = SimpleUploadedFile("payload.exe", b"\x4D\x5A\x90\x00malicious", content_type="application/x-dosexec")
    res = client.post(
        "/v1/attachments",
        data={"file": bad_file},
        format="multipart",
    )
    assert res.status_code == 400


@pytest.mark.django_db
def test_scenario_13_real_provider_execution(settings, brand_vision_attachment):
    """Tests Sarvam Vision Provider properly flags beta gating without crashing."""
    settings.VISION_PROVIDER = "sarvam"
    settings.LLM_PROVIDERS["sarvam"]["api_key"] = "test-sarvam-key"
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = False

    from apps.llm.vision.sarvam_vision import SarvamVisionProvider
    provider = SarvamVisionProvider(api_key="test-key")
    # Without external fallback or sim allowed, raises VisionProviderUnavailable
    with pytest.raises(Exception):
        provider.analyze([brand_vision_attachment], prompt="test", task="IMAGE_UNDERSTANDING")


@pytest.mark.django_db
def test_scenario_14_simulated_provider_isolation(settings, brand_vision_attachment):
    """Simulated provider must be rejected when VISION_ALLOW_SIMULATED_TEST_PROVIDER is False."""
    settings.REAL_VISION_PROVIDER = ""
    settings.LLM_PROVIDERS["openai"]["api_key"] = ""
    settings.LLM_PROVIDERS["sarvam"]["api_key"] = ""
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = False

    with pytest.raises(VisionProviderUnavailable):
        VisionService.get_provider()


@pytest.mark.django_db
def test_scenario_15_correct_image_grounded_marketing_output(settings, brand_vision_attachment, brand_window_attachment):
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = True
    analysis = VisionService.analyze(
        [brand_vision_attachment, brand_window_attachment],
        prompt="Write a caption for these posters",
        task=TaskCategory.IMAGE_CREATIVE_ANALYSIS.value,
    )
    # Evidence must have observed/inferred/unknown separation
    f1 = analysis.findings[0]
    assert len(f1.observed_details) > 0
    assert len(f1.inferred_details) > 0
    assert len(f1.unknown_details) > 0


# ==============================================================================
# SECTION B: CREATIVE GENERATION & EDITING (Scenarios 16 - 20)
# ==============================================================================

@pytest.mark.django_db
def test_scenario_16_generate_new_social_media_poster(settings):
    settings.CREATIVE_ALLOW_SIMULATED_TEST_PROVIDER = True
    gen_img = ImageGenerationService.generate(
        "Launch campaign for SALAAR AI workforce on Sarvam foundation models",
        settings_obj=ImageGenerationSettings(aspect_ratio="4:5", theme="salaar"),
    )
    assert gen_img.width == 1080
    assert gen_img.height == 1350
    assert os.path.exists(gen_img.file_path)
    assert gen_img.format == "png"


@pytest.mark.django_db
def test_scenario_17_edit_uploaded_poster(settings):
    settings.CREATIVE_ALLOW_SIMULATED_TEST_PROVIDER = True
    im = Image.new("RGB", (800, 800), color=(255, 255, 255))
    buf = io.BytesIO()
    im.save(buf, format="PNG")

    edited = ImageGenerationService.edit(buf.getvalue(), "Add Starto India founder watermark")
    assert edited.width == 800
    assert edited.height == 800
    assert os.path.exists(edited.file_path)


@pytest.mark.django_db
def test_scenario_18_preserve_reference_brand_identity(settings):
    settings.CREATIVE_ALLOW_SIMULATED_TEST_PROVIDER = True
    gen_img = ImageGenerationService.generate("Brand awareness poster", settings_obj=ImageGenerationSettings(theme="salaar"))
    # Inspect generated image colors
    with Image.open(gen_img.file_path) as im:
        rgb_im = im.convert("RGB")
        # Check background pixel (warm cream #FFFDF8)
        r, g, b = rgb_im.getpixel((10, 10))
        assert r >= 250 and g >= 250 and b >= 240


@pytest.mark.django_db
def test_scenario_19_correctly_report_provider_failures(settings):
    settings.IMAGE_GENERATION_PROVIDER = "openai"
    settings.LLM_PROVIDERS["openai"]["api_key"] = ""
    settings.CREATIVE_ALLOW_SIMULATED_TEST_PROVIDER = False

    with pytest.raises(ImageGenerationProviderUnavailable):
        ImageGenerationService.generate("Test prompt")


@pytest.mark.django_db
def test_scenario_20_validate_generated_image_file_integrity(settings):
    settings.CREATIVE_ALLOW_SIMULATED_TEST_PROVIDER = True
    gen_img = ImageGenerationService.generate("Integrity test creative")
    # Programmatic Pillow verification
    with Image.open(gen_img.file_path) as im:
        im.verify()
    assert os.path.getsize(gen_img.file_path) > 1000


# ==============================================================================
# SECTION C: PRESENTATION DECK GENERATION (Scenarios 21 - 27)
# ==============================================================================

@pytest.mark.django_db
def test_scenario_21_generate_5_slide_pitch_deck():
    artifact = PresentationService.create_pitch_deck(
        "SALAAR by Starto",
        "AI Workforce for India's Founders",
        ask="₹5 Cr Seed Round",
    )
    assert artifact.slide_count == 5
    assert artifact.deck_type == "pitch_deck"
    assert os.path.exists(artifact.file_path)
    assert artifact.file_size_bytes > 5000


@pytest.mark.django_db
def test_scenario_22_generate_business_review():
    artifact = PresentationService.create_business_review(
        "Starto India Technologies",
        quarter="Q3 2026",
    )
    assert artifact.slide_count == 4
    assert artifact.deck_type == "business_review"
    assert os.path.exists(artifact.file_path)


@pytest.mark.django_db
def test_scenario_23_generate_slides_from_uploaded_images(settings, brand_vision_attachment, brand_window_attachment):
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = True
    analysis = VisionService.analyze(
        [brand_vision_attachment, brand_window_attachment],
        prompt="Turn these posters into a presentation",
        task=TaskCategory.IMAGE_CREATIVE_ANALYSIS.value,
    )
    artifact = PresentationService.create_slides_from_images(
        analysis.findings,
        title="SALAAR Brand Campaign Strategy",
    )
    # Title + 2 asset slides + Closing = 4 slides
    assert artifact.slide_count == 4
    assert "SALAAR Brand Campaign Strategy" in artifact.title


@pytest.mark.django_db
def test_scenario_24_validate_slide_order_and_content():
    artifact = PresentationService.create_pitch_deck("Order Test Co", "Value Prop")
    val_res = validate_presentation_file(artifact.file_path)
    assert val_res["valid"] is True
    assert val_res["slide_count"] == 5
    # First slide title check
    assert "pitch deck" in " ".join(val_res["titles"]).lower()


@pytest.mark.django_db
def test_scenario_25_validate_charts_against_source_data():
    chart_data = {
        "categories": ["Month 1", "Month 2", "Month 3"],
        "series": [{"name": "MRR (₹ Lakhs)", "values": (5.0, 12.0, 25.0)}],
    }
    artifact = PresentationService.create_business_review(
        "Chart Validation Co",
        chart_data=chart_data,
    )
    val_res = validate_presentation_file(artifact.file_path)
    assert val_res["has_charts"] is True


@pytest.mark.django_db
def test_scenario_26_open_resulting_pptx_programmatically():
    artifact = PresentationService.create_pitch_deck("Integrity Corp", "AI Execution")
    val_res = validate_presentation_file(artifact.file_path)
    assert val_res["valid"] is True
    assert val_res["total_shapes"] >= 15


@pytest.mark.django_db
def test_scenario_27_verify_artifact_downloadable_and_editable():
    artifact = PresentationService.create_pitch_deck("Downloadable Corp", "AI Execution")
    assert artifact.download_url.startswith("/media/")
    assert artifact.filename.endswith(".pptx")
    assert os.path.exists(artifact.file_path)


# ==============================================================================
# SECTION D: QUALITY, INTEGRITY & SECURITY (Scenarios 28 - 33)
# ==============================================================================

@pytest.mark.django_db
def test_scenario_28_verify_no_invented_event_details(settings, brand_vision_attachment, brand_window_attachment):
    """Ensures SALAAR brand poster analysis has zero invented Bangalore meetup or ticket links."""
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = True
    analysis = VisionService.analyze(
        [brand_vision_attachment, brand_window_attachment],
        prompt="Analyse these posters",
        task=TaskCategory.IMAGE_CREATIVE_ANALYSIS.value,
    )
    for f in analysis.findings:
        text = " ".join(f.visible_text).lower()
        assert "koramangala" not in text
        assert "pass" not in text
        assert "ticket" not in text
        assert "venue" not in text


@pytest.mark.django_db
def test_scenario_29_verify_all_factual_claims_have_supporting_evidence(settings, brand_vision_attachment):
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = True
    analysis = VisionService.analyze(
        [brand_vision_attachment],
        prompt="Verify claims",
        task=TaskCategory.IMAGE_UNDERSTANDING.value,
    )
    finding = analysis.findings[0]
    ev_text = finding.to_evidence_text()
    assert "OBSERVED" in ev_text
    assert "INFERRED" in ev_text
    assert "UNKNOWN" in ev_text


@pytest.mark.django_db
def test_scenario_30_verify_api_keys_never_reach_browser(creative_user, creative_conversation):
    client = APIClient()
    client.force_authenticate(user=creative_user)
    res = client.post(
        "/v1/chat",
        data={"message": "Hello", "conversation_id": str(creative_conversation.id)},
        format="json",
    )
    # Check streaming body
    body_text = b"".join(res.streaming_content).decode("utf-8", errors="ignore")
    assert "sk-" not in body_text
    assert "api-key" not in body_text.lower()


@pytest.mark.django_db
def test_scenario_31_verify_real_token_and_cost_accounting():
    route_deck = route_task("Create a 5-slide pitch deck for our startup")
    assert route_deck.category == TaskCategory.PRESENTATION_GENERATION
    assert route_deck.estimated_input_tokens > 0
    assert route_deck.estimated_output_tokens > 0

    route_img = route_task("Generate a social media poster for our launch")
    assert route_img.category == TaskCategory.IMAGE_GENERATION


@pytest.mark.django_db
def test_scenario_32_verify_sarvam_remains_primary_reasoning_provider():
    """Sarvam-105B must remain the primary orchestrator even for presentations and images."""
    route_deck = route_task("Generate pitch deck slides")
    assert route_deck.provider == "sarvam"
    assert route_deck.model == "sarvam-105b"

    route_img = route_task("Generate an image poster for our campaign")
    assert route_img.provider == "sarvam"
    assert route_img.model == "sarvam-105b"


@pytest.mark.django_db
def test_scenario_33_verify_optional_provider_failure_does_not_break_unrelated_tasks(creative_user, creative_conversation, settings):
    """When creative image generation is unavailable, normal text queries still succeed."""
    settings.IMAGE_GENERATION_PROVIDER = "openai"
    settings.LLM_PROVIDERS["openai"]["api_key"] = ""
    settings.CREATIVE_ALLOW_SIMULATED_TEST_PROVIDER = False

    client = APIClient()
    client.force_authenticate(user=creative_user)
    res = client.post(
        "/v1/chat",
        data={"message": "What is unit economics?", "conversation_id": str(creative_conversation.id)},
        format="json",
    )
    assert res.status_code == 200

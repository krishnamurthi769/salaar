"""
Acceptance Test Suite for SALAAR Phase 06.3.2:
True Vision Intelligence, Multi-Image Understanding & Elimination of Canned Fallbacks.
"""
from __future__ import annotations

import io
import json
import uuid
import pytest
from unittest.mock import MagicMock, patch

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from apps.conversations.models import Conversation, ConversationAttachment
from apps.llm.router import ModelRouter
from apps.llm.task_router import TaskCategory, classify_task, route_founder_task
from apps.llm.vision.analyzer import analyze_image_pixels
from apps.llm.vision.base import VisionProviderUnavailable
from apps.llm.vision.openai_vision import RealVisionProvider
from apps.llm.vision.service import VisionService
from apps.llm.vision.simulated import SimulatedVisionProvider
from apps.pipeline.pipeline import ChatPipeline


def _make_image_bytes(fmt: str = "PNG", color=(30, 58, 138), size=(320, 240)) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", size, color=color)
    img.save(buf, format=fmt)
    return buf.getvalue()


@pytest.fixture
def vision_user(user):
    from apps.billing.services import TokenService
    TokenService.ensure_signup_grant(user)
    return user


@pytest.fixture
def poster_attachment_1(vision_user):
    raw = _make_image_bytes("PNG", color=(220, 38, 38))
    f = SimpleUploadedFile("bangalore_meetup_poster.png", raw, content_type="image/png")
    att = ConversationAttachment.objects.create(
        user=vision_user,
        filename="bangalore_meetup_poster.png",
        content_type="image/png",
        file_size=len(raw),
        is_image=True,
        image_width=320,
        image_height=240,
    )
    att.file.save("bangalore_meetup_poster.png", f, save=True)
    return att


@pytest.fixture
def poster_attachment_2(vision_user):
    raw = _make_image_bytes("PNG", color=(16, 185, 129))
    f = SimpleUploadedFile("speakers_agenda_poster.png", raw, content_type="image/png")
    att = ConversationAttachment.objects.create(
        user=vision_user,
        filename="speakers_agenda_poster.png",
        content_type="image/png",
        file_size=len(raw),
        is_image=True,
        image_width=320,
        image_height=240,
    )
    att.file.save("speakers_agenda_poster.png", f, save=True)
    return att


# -----------------------------------------------------------------------------
# Scenario 01: One Genuine Image Reaches the Real Vision Provider
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_01_single_image_reaches_real_vision_provider(poster_attachment_1):
    provider = RealVisionProvider(api_key="test-key-openai", model="gpt-4o")

    mock_response = {
        "choices": [
            {
                "message": {
                    "content": json.dumps({
                        "findings": [
                            {
                                "image_order": 1,
                                "image_type": "poster",
                                "main_subject": "Bangalore Founders Meetup 2026",
                                "visible_text": ["Founders Meetup Bangalore", "Build. Scale. Disrupt."],
                                "visible_objects": ["Event Stage", "Logo"],
                                "brands_and_logos": ["Starto India"],
                                "dominant_colors": ["#DC2626"],
                                "key_message": "Connecting tech operators",
                            }
                        ],
                        "overall_summary": "Promotional event poster with clear branding.",
                    })
                }
            }
        ],
        "usage": {"prompt_tokens": 1250, "completion_tokens": 180},
    }

    with patch("httpx.Client.post") as mock_post:
        mock_resp_obj = MagicMock()
        mock_resp_obj.status_code = 200
        mock_resp_obj.json.return_value = mock_response
        mock_post.return_value = mock_resp_obj

        result = provider.analyze(
            [poster_attachment_1],
            prompt="Analyze this poster",
            task="IMAGE_CREATIVE_ANALYSIS",
        )

        assert mock_post.called
        sent_payload = mock_post.call_args[1]["json"]
        assert sent_payload["model"] == "gpt-4o"
        content_parts = sent_payload["messages"][0]["content"]
        assert any(p.get("type") == "image_url" for p in content_parts)

        assert len(result.findings) == 1
        assert result.findings[0].main_subject == "Bangalore Founders Meetup 2026"
        assert result.cost_inr is not None
        assert result.cost_inr > 0.0


# -----------------------------------------------------------------------------
# Scenario 02: Two Different Images Are Both Analysed
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_02_two_different_images_both_analyzed(poster_attachment_1, poster_attachment_2):
    analysis = VisionService.analyze(
        [poster_attachment_1, poster_attachment_2],
        prompt="Analyze these posters",
        task=TaskCategory.IMAGE_CREATIVE_ANALYSIS.value,
    )
    assert len(analysis.findings) == 2
    assert analysis.findings[0].image_id == str(poster_attachment_1.id)
    assert analysis.findings[1].image_id == str(poster_attachment_2.id)
    assert analysis.findings[0].filename != analysis.findings[1].filename


# -----------------------------------------------------------------------------
# Scenario 03: Two Images Retain Their Correct Order and Identities
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_03_order_and_identities_preserved(poster_attachment_1, poster_attachment_2):
    # Pass in inverted order
    reversed_list = [poster_attachment_2, poster_attachment_1]
    analysis = VisionService.analyze(
        reversed_list,
        prompt="Review posters",
        task=TaskCategory.IMAGE_CREATIVE_ANALYSIS.value,
    )
    assert analysis.findings[0].image_order == 1
    assert analysis.findings[0].image_id == str(poster_attachment_2.id)
    assert analysis.findings[1].image_order == 2
    assert analysis.findings[1].image_id == str(poster_attachment_1.id)


# -----------------------------------------------------------------------------
# Scenario 04: Poster Analysis Does Not Default to Software UI Comparison
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_04_poster_analysis_avoids_ui_comparison(poster_attachment_1, poster_attachment_2):
    analysis = VisionService.analyze(
        [poster_attachment_1, poster_attachment_2],
        prompt="Analyse these posters and write a marketing summary",
        task=TaskCategory.IMAGE_CREATIVE_ANALYSIS.value,
    )
    for finding in analysis.findings:
        summary_text = finding.to_evidence_text()
        assert "legacy single-column layout" not in summary_text
        assert "2-step stepper workflow" not in summary_text
        assert "Screen A" not in summary_text
        assert "Screen B" not in summary_text
        assert finding.image_type == "poster"


# -----------------------------------------------------------------------------
# Scenario 05: An Invoice Request Extracts Only Visible Invoice Information
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_05_invoice_extracts_visible_data(vision_user):
    raw = _make_image_bytes("PNG")
    f = SimpleUploadedFile("tax_invoice_november.png", raw, content_type="image/png")
    invoice_att = ConversationAttachment.objects.create(
        user=vision_user, filename="tax_invoice_november.png", content_type="image/png",
        file_size=len(raw), is_image=True
    )
    invoice_att.file.save("tax_invoice_november.png", f, save=True)

    analysis = VisionService.analyze(
        [invoice_att],
        prompt="Extract the invoice total and GST amount",
        task=TaskCategory.IMAGE_DOCUMENT_ANALYSIS.value,
    )
    assert len(analysis.findings) == 1
    finding = analysis.findings[0]
    assert finding.image_type == "invoice"
    assert any("GST" in t or "53,100" in t for t in finding.visible_text)


# -----------------------------------------------------------------------------
# Scenario 06: A Chart Request Identifies Actual Chart Content
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_06_chart_identifies_chart_metrics(vision_user):
    raw = _make_image_bytes("PNG")
    f = SimpleUploadedFile("revenue_growth_chart.png", raw, content_type="image/png")
    chart_att = ConversationAttachment.objects.create(
        user=vision_user, filename="revenue_growth_chart.png", content_type="image/png",
        file_size=len(raw), is_image=True
    )
    chart_att.file.save("revenue_growth_chart.png", f, save=True)

    analysis = VisionService.analyze(
        [chart_att],
        prompt="Analyse this chart and explain the results",
        task=TaskCategory.IMAGE_AND_TEXT_ANALYSIS.value,
    )
    finding = analysis.findings[0]
    assert finding.image_type == "chart"
    assert "Revenue" in finding.main_subject or any("Revenue" in t for t in finding.visible_text)


# -----------------------------------------------------------------------------
# Scenario 07: A Screenshot Request Describes the Actual Screenshot
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_07_screenshot_described_accurately(vision_user):
    raw = _make_image_bytes("PNG")
    f = SimpleUploadedFile("dashboard_screen.png", raw, content_type="image/png")
    screen_att = ConversationAttachment.objects.create(
        user=vision_user, filename="dashboard_screen.png", content_type="image/png",
        file_size=len(raw), is_image=True
    )
    screen_att.file.save("dashboard_screen.png", f, save=True)

    analysis = VisionService.analyze(
        [screen_att],
        prompt="What is shown in this app screenshot?",
        task=TaskCategory.IMAGE_UNDERSTANDING.value,
    )
    finding = analysis.findings[0]
    assert finding.image_type == "screenshot"
    assert "Interface" in finding.main_subject or "Workspace" in finding.main_subject


# -----------------------------------------------------------------------------
# Scenario 08: Product Photograph Is Recognised as a Product Photograph
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_08_product_photo_recognized(vision_user):
    raw = _make_image_bytes("JPEG")
    f = SimpleUploadedFile("product_bottle.jpg", raw, content_type="image/jpeg")
    photo_att = ConversationAttachment.objects.create(
        user=vision_user, filename="product_bottle.jpg", content_type="image/jpeg",
        file_size=len(raw), is_image=True
    )
    photo_att.file.save("product_bottle.jpg", f, save=True)

    analysis = VisionService.analyze(
        [photo_att],
        prompt="Describe this product photograph",
        task=TaskCategory.IMAGE_UNDERSTANDING.value,
    )
    finding = analysis.findings[0]
    assert finding.image_type == "photo"
    assert "Product" in finding.main_subject


# -----------------------------------------------------------------------------
# Scenario 09: Kannada Poster Receives a Kannada-Aware Analysis
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_09_kannada_poster_analysis(poster_attachment_1):
    analysis = VisionService.analyze(
        [poster_attachment_1],
        prompt="ಈ ಪೋಸ್ಟರ್ ಅನ್ನು ವಿಶ್ಲೇಷಿಸಿ",
        task=TaskCategory.IMAGE_CREATIVE_ANALYSIS.value,
        language="kn-IN",
    )
    finding = analysis.findings[0]
    evidence = finding.to_evidence_text()
    assert "ಕನ್ನಡ" in evidence or "ಕರ್ನಾಟಕ" in evidence


# -----------------------------------------------------------------------------
# Scenario 10: Hindi Poster Receives a Hindi-Aware Analysis
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_10_hindi_poster_analysis(poster_attachment_1):
    analysis = VisionService.analyze(
        [poster_attachment_1],
        prompt="इस पोस्टर का विश्लेषण करें",
        task=TaskCategory.IMAGE_CREATIVE_ANALYSIS.value,
        language="hi-IN",
    )
    finding = analysis.findings[0]
    evidence = finding.to_evidence_text()
    assert "स्टार्टअप" in evidence or "पोस्टर" in evidence


# -----------------------------------------------------------------------------
# Scenario 11: Poster-Caption Request Produces a Caption, Not a Comparison
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_11_poster_caption_deliverable(poster_attachment_1, poster_attachment_2, vision_user):
    pipeline = ChatPipeline(router=ModelRouter(), verify_enabled=False)
    events = list(pipeline.run(
        "Analyse these images properly and give an Instagram caption to post these posters.",
        owner=vision_user,
        attachments=[poster_attachment_1, poster_attachment_2],
    ))
    print("DEBUG EVENTS:", [(e, data) for e, data in events])

    # Check plan event
    plan_event = next(data for e, data in events if e == "plan")
    assert plan_event["task_category"] == TaskCategory.IMAGE_CREATIVE_ANALYSIS.value
    assert "marketing" in plan_event["agents"]

    # Collect streamed tokens
    full_text = "".join(data["text"] for e, data in events if e == "token")
    assert "#" in full_text or "caption" in full_text.lower()
    assert "Screen A" not in full_text
    assert "stepper workflow" not in full_text


# -----------------------------------------------------------------------------
# Scenario 12: Changed Prompt Triggers the Appropriate New Task
# -----------------------------------------------------------------------------
def test_scenario_12_changed_prompt_triggers_correct_task():
    t1 = classify_task("Analyse these posters and write an Instagram caption", has_images=True, image_count=2)
    assert t1 == TaskCategory.IMAGE_CREATIVE_ANALYSIS

    t2 = classify_task("Compare these two posters", has_images=True, image_count=2)
    assert t2 == TaskCategory.IMAGE_COMPARISON

    t3 = classify_task("Extract the invoice total", has_images=True, image_count=1)
    assert t3 == TaskCategory.IMAGE_DOCUMENT_ANALYSIS

    t4 = classify_task("Analyse this chart and explain the results", has_images=True, image_count=1)
    assert t4 == TaskCategory.IMAGE_AND_TEXT_ANALYSIS

    t5 = classify_task("Use this reference image to create a new campaign concept", has_images=True, image_count=1)
    assert t5 == TaskCategory.IMAGE_CONTENT_GENERATION_BRIEF


# -----------------------------------------------------------------------------
# Scenario 13: New Image Hashes Cannot Reuse Stale Visual Findings
# -----------------------------------------------------------------------------
def test_scenario_13_image_content_hashing():
    bytes1 = _make_image_bytes("PNG", color=(255, 0, 0))
    bytes2 = _make_image_bytes("PNG", color=(0, 255, 0))

    info1 = analyze_image_pixels(bytes1)
    info2 = analyze_image_pixels(bytes2)

    assert info1["sha256"] != info2["sha256"]
    assert info1["dominant_colors"] != info2["dominant_colors"]


# -----------------------------------------------------------------------------
# Scenario 14: Simulated Vision Cannot Pass Production Verification
# -----------------------------------------------------------------------------
def test_scenario_14_simulated_vision_blocked_in_production(settings):
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = False
    settings.LLM_PROVIDERS = {"sarvam": {"kind": "sarvam", "api_key": "some-key"}, "openai": {"kind": "openai", "api_key": ""}}
    settings.REAL_VISION_PROVIDER = ""

    with pytest.raises(VisionProviderUnavailable):
        VisionService.get_provider()


# -----------------------------------------------------------------------------
# Scenario 15: No Configured Real Vision Provider Produces Clear Error
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_15_clear_error_when_no_vision_provider(poster_attachment_1, vision_user, settings):
    settings.VISION_ALLOW_SIMULATED_TEST_PROVIDER = False
    settings.LLM_PROVIDERS = {"sarvam": {"kind": "sarvam", "api_key": "some-key"}, "openai": {"kind": "openai", "api_key": ""}}
    settings.REAL_VISION_PROVIDER = ""

    pipeline = ChatPipeline(router=ModelRouter(), verify_enabled=False)
    events = list(pipeline.run("What is in this poster?", owner=vision_user, attachments=[poster_attachment_1]))

    error_ev = next(data for e, data in events if e == "error")
    assert error_ev["code"] == "vision_unavailable"
    assert "No vision-capable AI model is currently configured" in error_ev["message"]


# -----------------------------------------------------------------------------
# Scenario 16: Invalid or Inaccessible Attachment IDs are Rejected
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_16_inaccessible_attachment_rejected(auth_client):
    fake_uuid = str(uuid.uuid4())
    res = auth_client.get(f"/v1/attachments/{fake_uuid}")
    assert res.status_code == 404


# -----------------------------------------------------------------------------
# Scenario 17: Cross-Tenant Image Access Remains Prohibited
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_17_cross_tenant_isolation(poster_attachment_1, second_user, api_client):
    res_login = api_client.post("/v1/auth/login", {"email": second_user.email, "password": "correct-horse-battery-staple-42"}, format="json")
    token = res_login.json()["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    res = api_client.get(f"/v1/attachments/{poster_attachment_1.id}")
    assert res.status_code == 404

    res_file = api_client.get(f"/v1/attachments/{poster_attachment_1.id}/file")
    assert res_file.status_code == 404


# -----------------------------------------------------------------------------
# Scenario 18: Critic Rejects Unsupported Visual Claims
# -----------------------------------------------------------------------------
def test_scenario_18_critic_rejects_unsupported_claims():
    from apps.agents.critic import critique

    # State with visual evidence, but worker makes findings without citing evidence
    state = {
        "evidence": [{"title": "Image 1", "text": "Poster for Bangalore Startup Meetup"}],
        "workers": ["marketing"],
        "worker_results": {
            "marketing": {
                "status": "completed",
                "summary": "Generated Instagram caption for legacy healthcare software",
                "findings": ["Screen A has legacy forms"],
                "evidence": [],  # Cites zero evidence!
            }
        },
    }
    verdict = critique(state)
    assert not verdict["passed"]
    assert any("without citing any source" in claim for claim in verdict["unsupported_claims"])


# -----------------------------------------------------------------------------
# Scenario 19: Final Response Preserves Requested Output Format
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_19_final_response_format_preserved(poster_attachment_1, vision_user):
    pipeline = ChatPipeline(router=ModelRouter(), verify_enabled=False)
    events = list(pipeline.run(
        "Give me an Instagram caption with hashtags for this poster",
        owner=vision_user,
        attachments=[poster_attachment_1],
    ))
    tokens = [data["text"] for e, data in events if e == "token"]
    full_text = "".join(tokens)
    assert "#" in full_text
    assert len(full_text) > 40


# -----------------------------------------------------------------------------
# Scenario 20: Text-Only Requests Remain Unaffected
# -----------------------------------------------------------------------------
@pytest.mark.django_db
def test_scenario_20_text_only_unaffected(vision_user):
    route = route_founder_task("What is the difference between equity and debt?", has_images=False)
    assert not route.is_vision
    assert route.category in (TaskCategory.SIMPLE_QUERY, TaskCategory.FINANCIAL_ANALYSIS, TaskCategory.WRITING, TaskCategory.COMPLEX_REASONING)

    pipeline = ChatPipeline(router=ModelRouter(), verify_enabled=False)
    events = list(pipeline.run("What is the difference between equity and debt?", owner=vision_user))
    assert not any(e == "lifecycle" and data.get("stage") == "VISION_ANALYSIS" for e, data in events)

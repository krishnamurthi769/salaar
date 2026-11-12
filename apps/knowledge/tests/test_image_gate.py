"""An image never reaches the Knowledge Base before vision is qualified (Stage B, SIGN-01 condition).

`ingest_attachment_to_knowledge` refuses images by two independent checks: an image gate on the
attachment itself, and a filter that drops vision/OCR-derived segments. Every existing image test used
vision-derived segments, so the segment filter alone made them pass: deleting the image gate left all
of them green (mutation check, 2026-11-12). These cases are the inputs only the image gate stops: an
image whose text arrived some other way, with no segments or with a plain-text segment.
"""
import pytest
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile

from apps.conversations.models import ConversationAttachment
from apps.knowledge.knowledge_ingestion import ingest_attachment_to_knowledge
from apps.knowledge.models import Document
from apps.organisations.models import default_organization_for

TEXT = "Poster says the launch budget is 5 lakh rupees for the Pune pilot."


def _image_attachment(segments):
    user = get_user_model().objects.create_user(email=f"img{len(segments)}@example.com", password="x")
    att = ConversationAttachment(
        user=user, organization=default_organization_for(user), filename="poster.png",
        content_type="image/png", file_size=128, is_image=True, segments=segments, extracted_text=TEXT,
    )
    att.file.save("poster.png", ContentFile(b"\x89PNG\r\n\x1a\nnot-a-real-image"), save=True)
    return att


@pytest.mark.django_db
@pytest.mark.parametrize("segments", [
    [],                                         # text with no segments
    [{"text": TEXT, "method": "text"}],         # a segment that is not marked vision/OCR
], ids=["no-segments", "plain-text-segment"])
def test_an_image_with_extracted_text_is_never_persisted_to_the_knowledge_base(segments):
    result = ingest_attachment_to_knowledge(_image_attachment(segments), mode=Document.IngestionMode.KNOWLEDGE_BASE)
    assert result.persisted is False
    assert result.document is None
    assert "vision qualification" in result.reason
    assert Document.objects.count() == 0

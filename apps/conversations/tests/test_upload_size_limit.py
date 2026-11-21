"""UPLOAD-SIZE-01: a file over 25 MB gets a clear 413, never a server error (item 7, M2)."""
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.conversations.models import ConversationAttachment
from apps.organisations.models import Membership, Organization

LIMIT = 25 * 1024 * 1024


@pytest.fixture
def client(db):
    user = User.objects.create_user(email="size_limit@example.com", password="pw-123456!")
    org = Organization.objects.create(name="Size Limit Org")
    Membership.objects.create(user=user, organization=org, role="owner")
    api = APIClient(raise_request_exception=False)
    api.force_authenticate(user=user)
    return api


def test_over_25_mb_is_a_clear_413_not_a_500(client):
    big = SimpleUploadedFile("big_notes.txt", b"a" * (LIMIT + 1), content_type="text/plain")
    response = client.post("/v1/attachments", {"file": big}, format="multipart")
    assert response.status_code == 413
    assert response.json() == {"code": "file_too_large", "message": "This file is larger than 25 MB."}
    assert not ConversationAttachment.objects.exists()


def test_a_small_file_still_uploads(client):
    small = SimpleUploadedFile("notes.txt", b"Shop opens at nine.\n\nClosed on Mondays.", content_type="text/plain")
    response = client.post("/v1/attachments", {"file": small}, format="multipart")
    assert response.status_code == 201
    assert response.json()["filename"] == "notes.txt"


def test_an_executable_is_still_refused_as_malicious(client):
    exe = SimpleUploadedFile("tool.exe", b"MZ\x90\x00", content_type="application/octet-stream")
    response = client.post("/v1/attachments", {"file": exe}, format="multipart")
    assert response.status_code == 400
    assert response.json()["code"] == "malicious_file"

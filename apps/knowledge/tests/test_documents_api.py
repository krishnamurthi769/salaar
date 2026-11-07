import pytest
from django.urls import reverse

from apps.knowledge.models import Document

PASSWORD = "correct-horse-battery-staple-42"


@pytest.fixture
def client_with_token(api_client, db):
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.create_user(email="docs@example.com", password=PASSWORD)
    token = api_client.post(
        "/v1/auth/login", {"email": user.email, "password": PASSWORD}, format="json"
    ).json()["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return api_client, user


@pytest.mark.django_db
def test_upload_inline_text_indexes_a_document(client_with_token):
    client, user = client_with_token
    response = client.post(
        reverse("document-list"),
        {"title": "EV market", "text": "Demand for EV servicing in Hyderabad is rising."},
        format="json",
    )
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "indexed"
    assert body["chunk_count"] >= 1
    assert Document.objects.filter(owner=user).count() == 1


@pytest.mark.django_db
def test_upload_a_file(client_with_token):
    from django.core.files.uploadedfile import SimpleUploadedFile

    client, _ = client_with_token
    upload = SimpleUploadedFile("notes.md", b"# Notes\n\nSome market notes.", content_type="text/markdown")
    response = client.post(reverse("document-list"), {"file": upload}, format="multipart")
    assert response.status_code == 202
    assert response.json()["title"] == "notes.md"


@pytest.mark.django_db
def test_unsupported_file_type_is_rejected(client_with_token):
    from django.core.files.uploadedfile import SimpleUploadedFile

    client, _ = client_with_token
    upload = SimpleUploadedFile("pic.gif", b"GIF89a", content_type="image/gif")
    response = client.post(reverse("document-list"), {"file": upload}, format="multipart")
    assert response.status_code == 415
    assert set(response.json()) == {"code", "message", "retryable", "trace_id"}


@pytest.mark.django_db
def test_search_endpoint_returns_evidence_with_sources(client_with_token):
    client, _ = client_with_token
    client.post(reverse("document-list"),
                {"title": "EV market", "text": "Demand for EV servicing in Hyderabad is rising."},
                format="json")
    response = client.post(reverse("search"), {"query": "EV servicing demand Hyderabad"}, format="json")
    assert response.status_code == 200
    body = response.json()
    assert body["evidence"]
    assert body["evidence"][0]["title"] == "EV market"
    assert body["evidence"][0]["source_ref"]


@pytest.mark.django_db
def test_a_user_cannot_see_another_users_document(client_with_token):
    client, _ = client_with_token
    from django.contrib.auth import get_user_model

    other = get_user_model().objects.create_user(email="other@example.com", password=PASSWORD)
    document = Document.objects.create(owner=other, title="Private")
    response = client.get(reverse("document-detail", args=[document.id]))
    assert response.status_code == 404


@pytest.mark.django_db
def test_documents_require_authentication(api_client):
    assert api_client.get(reverse("document-list")).status_code == 401

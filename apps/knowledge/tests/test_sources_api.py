"""The connector surface: who can see what, and who can change it."""
import pytest

from apps.knowledge.models import Document, KnowledgeSource

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff(django_user_model):
    return django_user_model.objects.create_user(
        email="ops@example.com", password="x" * 14, full_name="Ops", is_staff=True)


def auth(client, user):
    from rest_framework.test import APIClient

    api = APIClient()
    api.force_authenticate(user)
    return api


def test_connecting_a_source_requires_authentication(api_client):
    assert api_client.get("/v1/sources").status_code == 401
    assert api_client.post("/v1/sources", {"name": "x", "kind": "rss"}, format="json").status_code == 401


def test_a_staff_connector_becomes_part_of_the_shared_corpus(user, staff):
    api = auth(None, staff)
    response = api.post("/v1/sources", {"name": "ecosystem", "kind": "rss",
                                        "url": "https://example.com/feed.xml"}, format="json")
    assert response.status_code == 201
    source = KnowledgeSource.objects.get(name="ecosystem")
    assert source.visibility == Document.Visibility.SHARED
    assert source.access_scope == "public"
    assert source.owner.email == "ecosystem@salaar.local"


def test_a_normal_user_connects_a_private_source(user):
    api = auth(None, user)
    response = api.post("/v1/sources", {"name": "my-feed", "kind": "rss",
                                        "url": "https://example.com/private.xml"}, format="json")
    assert response.status_code == 201
    source = KnowledgeSource.objects.get(name="my-feed")
    assert source.visibility == Document.Visibility.PRIVATE
    assert source.owner == user


def test_a_normal_user_sees_the_shared_corpus_but_not_anothers_private_feed(user, fresh_user, staff):
    KnowledgeSource.objects.create(name="shared-feed", kind="rss",
                                   url="https://e.com/a", visibility=Document.Visibility.SHARED)
    KnowledgeSource.objects.create(name="someone-elses", kind="rss",
                                   url="https://e.com/b", owner=fresh_user,
                                   visibility=Document.Visibility.PRIVATE)
    names = [s["name"] for s in auth(None, user).get("/v1/sources").json()["sources"]]
    assert "shared-feed" in names
    assert "someone-elses" not in names


def test_the_wiring_is_hidden_from_a_non_staff_caller(user):
    KnowledgeSource.objects.create(name="shared-feed", kind="rss",
                                   url="https://secret.example.com/token=abc",
                                   config={"headers": {"Authorization": "Bearer hunter2"}},
                                   visibility=Document.Visibility.SHARED)
    payload = auth(None, user).get("/v1/sources").json()["sources"][0]
    assert "url" not in payload and "config" not in payload
    assert "secret.example.com" not in str(payload)
    assert payload["name"] == "shared-feed"


def test_a_staff_caller_sees_the_wiring(staff):
    KnowledgeSource.objects.create(name="shared-feed", kind="rss", url="https://e.com/a")
    payload = auth(None, staff).get("/v1/sources").json()["sources"][0]
    assert payload["url"] == "https://e.com/a"


def test_a_feed_without_a_url_is_rejected(staff):
    response = auth(None, staff).post("/v1/sources", {"name": "bad", "kind": "rss"},
                                      format="json")
    assert response.status_code == 400
    assert "url" in response.data["message"]


def test_a_non_http_url_is_rejected(staff):
    response = auth(None, staff).post(
        "/v1/sources", {"name": "bad", "kind": "rss", "url": "file:///etc/passwd"},
        format="json")
    assert response.status_code == 400
    assert "http" in response.data["message"]


def test_a_file_source_without_a_directory_is_rejected(staff):
    response = auth(None, staff).post(
        "/v1/sources", {"name": "bad", "kind": "file_drop", "config": {}}, format="json")
    assert response.status_code == 400
    assert "directory" in response.data["message"]


def test_a_normal_user_cannot_refresh_a_shared_source(user):
    KnowledgeSource.objects.create(name="shared-feed", kind="rss", url="https://e.com/a",
                                   visibility=Document.Visibility.SHARED)
    response = auth(None, user).post("/v1/sources/shared-feed/refresh")
    assert response.status_code == 403


def test_connecting_the_same_name_twice_updates_rather_than_duplicates(staff):
    api = auth(None, staff)
    api.post("/v1/sources", {"name": "one", "kind": "rss", "url": "https://e.com/a"},
             format="json")
    api.post("/v1/sources", {"name": "one", "kind": "rss", "url": "https://e.com/b"},
             format="json")
    assert KnowledgeSource.objects.filter(name="one").count() == 1
    assert KnowledgeSource.objects.get(name="one").url == "https://e.com/b"

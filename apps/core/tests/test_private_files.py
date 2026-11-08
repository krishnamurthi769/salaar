"""Private file storage (P0-B3, D-02/D-03).

The public media route must not hand out files to anyone: a valid, unexpired signature
bound to the exact path is required (D-02), the path can never escape MEDIA_ROOT into a
sibling or parent (D-03), and private uploads are not served from this route at all.
"""
import pytest
from django.http import Http404
from rest_framework.test import APIClient

from apps.core.signed_media import sign_media_path, signed_media_url


def _write(root, relpath, data=b"x"):
    path = root / relpath
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.mark.django_db
def test_an_unsigned_request_is_denied(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    _write(tmp_path, "presentations/abc/deck.pptx", b"DECK")
    # Was public (200). Now a bare path is not enough.
    assert APIClient().get("/media/presentations/abc/deck.pptx").status_code == 403


@pytest.mark.django_db
def test_a_valid_signed_url_serves_the_file(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    _write(tmp_path, "presentations/abc/deck.pptx", b"DECK")
    resp = APIClient().get(signed_media_url("presentations/abc/deck.pptx"))
    assert resp.status_code == 200
    assert b"".join(resp.streaming_content) == b"DECK"


@pytest.mark.django_db
def test_a_tampered_or_mismatched_token_is_denied(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    _write(tmp_path, "presentations/abc/deck.pptx", b"DECK")
    client = APIClient()
    assert client.get("/media/presentations/abc/deck.pptx?token=nonsense").status_code == 403
    # A token signed for a different file must not unlock this one.
    other = sign_media_path("presentations/abc/OTHER.pptx")
    assert client.get(f"/media/presentations/abc/deck.pptx?token={other}").status_code == 403


@pytest.mark.django_db
def test_the_view_blocks_a_path_that_escapes_media_root(settings, tmp_path, rf):
    media = tmp_path / "media"
    media.mkdir()
    settings.MEDIA_ROOT = str(media)
    sibling = tmp_path / "media_secret"
    sibling.mkdir()
    (sibling / "x.txt").write_bytes(b"SECRET")

    from config.urls import serve_media_download

    evil = "../media_secret/x.txt"
    request = rf.get(f"/media/{evil}", {"token": sign_media_path(evil)})
    with pytest.raises(Http404):
        serve_media_download(request, evil)


@pytest.mark.django_db
def test_private_uploads_are_not_served_from_the_public_route(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    _write(tmp_path, "attachments/2026/11/08/private.txt", b"PRIVATE")
    # Even a correctly signed attachment URL is refused here: attachments are served only by
    # their owner-scoped endpoint.
    assert APIClient().get(signed_media_url("attachments/2026/11/08/private.txt")).status_code == 404


def test_the_verifier_enforces_expiry_and_path_binding():
    from apps.core.signed_media import verify_media_token

    token = sign_media_path("presentations/abc/deck.pptx")
    assert verify_media_token(token, "presentations/abc/deck.pptx") is True
    # A token older than the allowed age is rejected.
    assert verify_media_token(token, "presentations/abc/deck.pptx", max_age=-1) is False
    # A token is bound to its path.
    assert verify_media_token(token, "presentations/abc/other.pptx") is False
    assert verify_media_token("garbage", "presentations/abc/deck.pptx") is False

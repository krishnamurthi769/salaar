"""Signed, expiring links for files served from MEDIA_ROOT.

A media URL is not public: it carries a signature bound to the exact relative path, so a
link cannot be reused for another file and stops working after MEDIA_URL_MAX_AGE. Private
uploads (attachments, document originals) are never served this way — they go through their
owner-scoped endpoints, which check who is asking.
"""
from __future__ import annotations

from django.conf import settings
from django.core import signing

_SALT = "salaar.media.download"


def _normalise(relpath: str) -> str:
    return str(relpath).replace("\\", "/").lstrip("/")


def sign_media_path(relpath: str) -> str:
    """A token that authorises exactly this relative path."""
    return signing.dumps(_normalise(relpath), salt=_SALT)


def signed_media_url(relpath: str) -> str:
    """A ready-to-use download URL: the media path plus its signature."""
    relpath = _normalise(relpath)
    prefix = str(getattr(settings, "MEDIA_URL", "/media/")).rstrip("/")
    return f"{prefix}/{relpath}?token={sign_media_path(relpath)}"


def verify_media_token(token: str, relpath: str, *, max_age: int | None = None) -> bool:
    """True only when the token is a valid, unexpired signature for this exact path."""
    if not token:
        return False
    if max_age is None:
        max_age = int(getattr(settings, "MEDIA_URL_MAX_AGE", 7 * 24 * 3600))
    try:
        signed = signing.loads(token, salt=_SALT, max_age=max_age)
    except signing.BadSignature:
        return False
    return _normalise(signed) == _normalise(relpath)

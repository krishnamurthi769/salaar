"""Every error must carry a reason a human can act on."""
import pytest
from rest_framework import exceptions
from rest_framework.test import APIClient

from apps.core.errors import _flatten, _looks_unmigrated, exception_handler

pytestmark = pytest.mark.django_db


def test_a_field_validation_error_names_the_field_and_the_reason():
    """The bug this pins: reading only a top-level 'detail' key returned 'None'."""
    exc = exceptions.ValidationError({"password": ["This password is too common."]})
    response = exception_handler(exc, {})
    assert response.status_code == 400
    assert response.data["message"] == "password: This password is too common."
    assert "None" not in response.data["message"]


def test_several_errors_are_all_reported():
    exc = exceptions.ValidationError({"email": ["Enter a valid email address."],
                                      "password": ["This password is too short."]})
    message = exception_handler(exc, {}).data["message"]
    assert "email: Enter a valid email address." in message
    assert "password: This password is too short." in message


def test_a_non_field_error_is_not_prefixed():
    exc = exceptions.ValidationError({"non_field_errors": ["Passwords do not match."]})
    assert exception_handler(exc, {}).data["message"] == "Passwords do not match."


def test_a_plain_api_exception_keeps_its_detail():
    exc = exceptions.PermissionDenied("You do not have permission to do that.")
    response = exception_handler(exc, {})
    assert response.status_code == 403
    assert response.data["message"] == "You do not have permission to do that."


def test_an_empty_error_still_says_something():
    assert exception_handler(exceptions.ValidationError({}), {}).data["message"]


def test_the_payload_shape_is_unchanged():
    exc = exceptions.ValidationError({"a": ["b"]})
    assert set(exception_handler(exc, {}).data) == {"code", "message", "retryable", "trace_id"}


def test_flatten_handles_nesting_and_lists():
    assert _flatten(["one", "two"]) == ["one", "two"]
    # the innermost field name is the useful one
    assert _flatten({"a": {"b": ["c"]}}) == ["b: c"]
    assert _flatten(None) == []


def test_signup_reports_why_a_password_was_rejected():
    """End to end, through the real endpoint."""
    client = APIClient()
    response = client.post(
        "/v1/auth/signup",
        {"email": "someone@example.com", "full_name": "Someone", "password": "Password1234"},
        format="json",
    )
    assert response.status_code == 400
    assert "password" in response.data["message"]
    assert "common" in response.data["message"].lower()


def test_an_unmigrated_database_is_explained_not_dumped():
    """The failure that cost real time twice: a stack trace naming whichever table the
    first query happened to touch, instead of "you have not migrated"."""
    from django.db.utils import ProgrammingError

    exc = ProgrammingError('relation "ops_audit_log" does not exist')
    response = exception_handler(exc, {})
    assert response is not None
    assert response.status_code == 503
    assert response.data["code"] == "database_not_migrated"
    assert "manage.py migrate" in response.data["message"]


def test_an_ordinary_database_error_is_not_masked():
    """Only the unmigrated signature is intercepted; real faults still surface."""
    from django.db.utils import ProgrammingError

    assert _looks_unmigrated(ProgrammingError("syntax error at or near SELCT")) is False
    assert _looks_unmigrated(ValueError("does not exist")) is False


def test_the_login_page_agrees_with_the_password_rule():
    """The browser refused passwords shorter than 12 while the server accepted 10, so a
    user with an 11-character password could not sign in at all. The two must agree."""
    import re
    from pathlib import Path

    from django.conf import settings

    html = Path(settings.BASE_DIR, "frontend", "login.html").read_text()
    field = re.search(r'id="password"[^>]*minlength="(\d+)"', html, re.S)
    assert field, "the password field should declare its minimum length"

    server_min = next(
        (v.get("OPTIONS", {}).get("min_length")
         for v in settings.AUTH_PASSWORD_VALIDATORS
         if v["NAME"].endswith("MinimumLengthValidator")),
        None,
    )
    assert int(field.group(1)) == server_min, (
        f"login.html says {field.group(1)}, the server says {server_min} — "
        "the stricter one silently blocks sign-in"
    )


def test_the_file_picker_never_hides_the_users_own_files():
    """An accept filter made the dialog look empty and hid the person's own documents.
    Show everything; let the server say plainly what it cannot read."""
    from pathlib import Path

    from django.conf import settings

    html = Path(settings.BASE_DIR, "frontend", "documents.html").read_text()
    assert 'accept=' not in html, "the picker must not filter the file list"

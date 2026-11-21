"""DEF-CC-050 (SIGN-35): a question's files say whether they can be kept, so the screen never offers to keep a scan."""
from __future__ import annotations

import pytest

from apps.conversations.tests.test_keep_file import _ask, _founder, _keep, _scan_pdf, _upload, chat  # noqa: F401


@pytest.mark.django_db
def test_a_restored_question_says_a_scan_cannot_be_kept_and_a_text_file_can(chat):  # noqa: F811
    user, client = _founder()
    text_id = _upload(client, "notes.txt", b"The shop opens at nine and is closed on Mondays.")
    scan_id = _upload(client, "scanned_lease.pdf", _scan_pdf(), "application/pdf")
    conv = _ask(client, "What do these say?", attachment_ids=[text_id, scan_id])["conversation"][0]["conversation_id"]

    files = {a["filename"]: a for m in client.get(f"/v1/conversations/{conv}").json()["messages"]
             if m["role"] == "user" for a in m["attachments"]}
    assert files["notes.txt"]["keepable"] is True
    assert files["scanned_lease.pdf"]["keepable"] is False
    # The flag agrees with the keep endpoint itself.
    assert _keep(client, scan_id).status_code == 422
    assert _keep(client, text_id).status_code in (200, 202)


@pytest.mark.django_db
def test_keepable_is_a_status_never_file_content(chat):  # noqa: F811
    user, client = _founder()
    text_id = _upload(client, "notes.txt", b"Private: the supplier code is 7731.")
    conv = _ask(client, "Summarise", attachment_ids=[text_id])["conversation"][0]["conversation_id"]
    restored = [a for m in client.get(f"/v1/conversations/{conv}").json()["messages"] if m["role"] == "user"
                for a in m["attachments"]][0]
    assert restored["keepable"] is True
    assert "7731" not in str(restored)

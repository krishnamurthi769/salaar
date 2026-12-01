"""DEF-CC-058 (SIGN-46, CC_FINISH_SPEC.md 3; rule 12 - lifts only): an email or Indian phone number the founder gave in
this request (their question or their own attached files) is not a "data leak" when the answer repeats it.

Found in the paid after-runs of 2026-12-01: an answer about the owner's own resume was blocked as a data leak. Every
other finding still blocks: secrets, keys, passwords, cards, Aadhaar, PAN, and any email or phone the founder did not
give. Without founder inputs the check is exactly as before. No model, no network.
"""
import io
import random

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from rest_framework.test import APIClient

from apps.guardrails.output import verify

RESUME = ("Krishna Example - Founder. Email: founder.example@startoindia.test  Phone: +91 98765 43210. "
          "Built SALAAR, an AI workforce for Indian founders.")
OWN_EMAIL, OWN_PHONE = "founder.example@startoindia.test", "9876543210"


def _leaks(answer, founder_inputs=""):
    return verify(answer, evidence=[], founder_inputs=founder_inputs, emit_counters=False).pii_leaks


def test_the_founders_own_email_and_phone_are_not_a_leak():
    answer = f"Your resume lists {OWN_EMAIL} and {OWN_PHONE} as your contact details."
    assert set(_leaks(answer)) == {"email", "phone_in"}          # before: blocked
    assert _leaks(answer, RESUME) == []                         # now: theirs


def test_matching_ignores_email_case_and_phone_spacing():
    answer = f"Write to {OWN_EMAIL.upper()} or call +91-9876543210."
    assert _leaks(answer, RESUME) == []
    # ...and the founder's own file may write the email with capitals.
    assert _leaks(f"Write to {OWN_EMAIL}.", RESUME.replace(OWN_EMAIL, "Founder.Example@StartoIndia.test")) == []


def test_someone_elses_contact_still_blocks():
    answer = "Contact the investor at investor.private@fund.test or 9123456780 before Friday."
    assert set(_leaks(answer, RESUME)) == {"email", "phone_in"}


@pytest.mark.parametrize("secret,kind", [
    ("sk-ABCDEFGHIJKLMNOPQRSTUVWX", "api_key"),
    ("password: hunter2hunter2", "password"),
    ("1234 5678 9012", "aadhaar"),
    ("ABCDE1234F", "pan"),
    ("4111 1111 1111 1111", "credit_card"),
])
def test_secrets_and_id_numbers_always_block_even_if_the_founder_gave_them(secret, kind):
    inputs = RESUME + " " + secret
    assert kind in _leaks(f"Your file says {secret}.", inputs)


# ------------------------------------------------------------------ rule 12: lifts only (property test)
OTHER = ["someone@other.test", "9001122334", "sk-ZYXWVUTSRQPONMLKJIHGFEDC", "1111 2222 3333", "QWERT9876Y",
         "password: opensesame1", "AKIAABCDEFGHIJKLMNOP"]
OWN = [OWN_EMAIL, OWN_PHONE, "+91 98765 43210", OWN_EMAIL.title()]
WORDS = "rent deposit lease month budget plan founder kitchen licence cash".split()


def test_the_change_only_lifts_and_only_for_the_founders_own_contacts():
    rng = random.Random(58)
    changed = 0
    for _ in range(400):
        parts = [" ".join(rng.choice(WORDS) for _ in range(rng.randint(4, 10)))]
        for _ in range(rng.randint(0, 3)):
            parts.append(rng.choice(OWN + OTHER))
        answer = ". ".join(parts) + "."
        before = verify(answer, evidence=[], emit_counters=False)
        after = verify(answer, evidence=[], founder_inputs=RESUME, emit_counters=False)
        # Nothing blocked for another reason is released; every leak left is one that was there before.
        assert set(after.pii_leaks) <= set(before.pii_leaks), answer
        lost = set(before.pii_leaks) - set(after.pii_leaks)
        assert lost <= {"email", "phone_in"}, (answer, lost)
        if after.status != before.status:
            assert before.status == "BLOCK" and after.status != "BLOCK", answer
            assert not (set(after.pii_leaks)), answer
            changed += 1
        for kind in ("api_key", "aws_key", "password", "aadhaar", "pan", "credit_card"):
            assert (kind in before.pii_leaks) == (kind in after.pii_leaks), (kind, answer)
        # Everything the leak rule does not own is identical.
        for key in ("faithfulness", "checked", "unsupported", "unsourced_money", "scope_ok", "instructions_echoed"):
            assert getattr(before, key) == getattr(after, key), (key, answer)
    assert changed > 0


# ------------------------------------------------------------------ through the real endpoints
def _pdf(text):
    from reportlab.pdfgen import canvas
    buf = io.BytesIO(); c = canvas.Canvas(buf); c.drawString(40, 750, text[:110]); c.drawString(40, 730, text[110:])
    c.showPage(); c.save()
    return buf.getvalue()


@pytest.mark.django_db
def test_an_answer_about_the_founders_own_resume_is_released(monkeypatch):
    from apps.billing.services import TokenService
    from apps.conversations.models import ConversationAttachment
    from apps.llm.providers.fake import FakeProvider
    from apps.llm.router import ModelRouter
    from apps.pipeline.pipeline import ChatPipeline

    user = get_user_model().objects.create_user(email="def-cc-058@example.com", password="x" * 12)
    TokenService.ensure_signup_grant(user)
    api = APIClient(); api.force_authenticate(user=user)
    res = api.post("/v1/attachments", {"file": SimpleUploadedFile("resume.pdf", _pdf(RESUME), content_type="application/pdf")},
                   format="multipart")
    assert res.status_code == 201, res.content
    att = ConversationAttachment.objects.get(id=res.json()["id"])
    reply = f"This resume belongs to Krishna Example, reachable at {OWN_EMAIL} and +91 98765 43210."
    router = ModelRouter(providers={"fake": FakeProvider(reply=reply)})
    events = list(ChatPipeline(router=router, verify_enabled=True).run("Analysis this", owner=user, attachments=[att]))
    warnings = [d for e, d in events if e == "warning" and d.get("code") == "critic_blocked_deliverable"]
    reasons = [r for w in warnings for r in w.get("reasons", [])]
    assert "data_leak" not in reasons, warnings

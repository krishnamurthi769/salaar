"""DEF-CC-024: verification sees every segment of an attached document; the prompt keeps the retrieved segments.

G2 step 3 made the composer, the Critic and verify() all see only the top 16 segments, so a true claim from an
unretrieved page of a long attachment was judged unsupported (measured: 53 of 633 true-claim checks, all from the one
document with more segments than top_k). Spec: DEF-CC-024_SPEC.md v0.3 (SIGN-06), D1 amended to every segment
in §12 (SIGN-07). Fake LLM only; no paid calls. The file name keeps "fulltext" from v0.3, as do the approved
setting names.
"""
import io
import logging
import random
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APIClient

from apps.guardrails import output as O
from apps.guardrails.output import verify
from apps.knowledge.retrieval import Evidence

# ---- fixtures -----------------------------------------------------------------------------------------------------

PAGES = 28
CLAIM = "The lift maintenance charge is Rs 7,450 per quarter."
WRONG = "The lift maintenance charge is Rs 7,451 per quarter."
QUESTION = "Give me an overview of the attached document."


def _page_text(n: int) -> str:
    if n == PAGES:
        return "Clause 28. The lift maintenance charge is Rs 7,450 per quarter, payable in advance."
    return f"Clause {n}. Bay {n} signage follows the standard layout, reviewed in month {n + 2}."


def _lease_pdf() -> bytes:
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for n in range(1, PAGES + 1):
        c.drawString(72, 750, _page_text(n))
        c.showPage()
    c.save()
    return buf.getvalue()


def _ev(text, title="doc", attachment_id="", chunk_id="c"):
    return Evidence(chunk_id=chunk_id, document_id="d", title=title, source=title, source_ref=title,
                    source_date=None, score=1.0, text=text, attachment_id=attachment_id)


def _att(att_id, text, filename="lease.pdf"):
    return SimpleNamespace(id=att_id, filename=filename, extracted_text=text, is_image=False, segments=[])


@pytest.fixture
def user(db):
    from apps.billing.services import TokenService
    u = get_user_model().objects.create_user(email="def-cc-024@example.com", password="x")
    TokenService.ensure_signup_grant(u)
    return u


def _upload(user, name, data):
    from apps.conversations.models import ConversationAttachment
    api = APIClient()
    api.force_authenticate(user=user)
    res = api.post("/v1/attachments", {"file": SimpleUploadedFile(name, data)}, format="multipart")
    assert res.status_code == 201, res.content
    return ConversationAttachment.objects.get(id=res.json()["id"])


def _run(user, reply, attachments, monkeypatch=None, capture=None):
    from apps.llm.providers.fake import FakeProvider
    from apps.llm.router import ModelRouter
    from apps.pipeline.pipeline import ChatPipeline
    if capture is not None:
        import apps.pipeline.pipeline as P
        real = P.build_messages

        def spy(*a, **k):
            capture.append(list(k.get("evidence") or []))
            return real(*a, **k)
        monkeypatch.setattr(P, "build_messages", spy)
    pipeline = ChatPipeline(router=ModelRouter(providers={"fake": FakeProvider(reply=reply)}), verify_enabled=True)
    return list(pipeline.run(QUESTION, owner=user, attachments=attachments))


def _checker_results(monkeypatch):
    """DEF-009-C (SIGN-24): a BLOCKED answer's event no longer carries its sentences, so tests that judge the checker
    read the checker's own result, recorded here as it returns."""
    import apps.guardrails.output as output_mod

    results, real = [], output_mod.verify

    def spy(*a, **k):
        verdict = real(*a, **k)
        results.append(verdict.as_dict())
        return verdict
    monkeypatch.setattr(output_mod, "verify", spy)
    return results


def _answer_stage(events):
    stages = [d for e, d in events if e == "verification" and d.get("stage") == "answer"]
    assert stages, f"no answer verification in {[e for e, _ in events]}"
    return stages[-1]


# ---- T1: the defect, through the real pipeline ----------------------------------------------------------------------

@pytest.mark.django_db
def test_t1_true_claim_from_an_unretrieved_page_is_supported(user):
    att = _upload(user, "lease.pdf", _lease_pdf())
    assert len(att.segments) == PAGES
    events = _run(user, CLAIM, [att])
    cited_pages = [d.get("location", {}).get("page") for e, d in events if e == "citation"]
    assert PAGES not in cited_pages, "fixture broken: page 28 was retrieved, so this would not test DEF-CC-024"
    stage = _answer_stage(events)
    assert stage["unsupported"] == [], stage


@pytest.mark.django_db
def test_t1b_a_wrong_figure_stays_unsupported_with_full_text(user, monkeypatch):
    # Before DEF-009-C this read `unsupported` from the answer's event. That event no longer carries a blocked
    # answer's text, so the same assertion is made on the checker's own result; the event keeps only the count.
    results = _checker_results(monkeypatch)
    att = _upload(user, "lease.pdf", _lease_pdf())
    stage = _answer_stage(_run(user, WRONG, [att]))
    assert results[-1]["unsupported"] == [WRONG]
    assert stage["unsupported_count"] == 1 and WRONG not in str(stage)


# ---- T2: test-sized version of the measurement ----------------------------------------------------------------------

def test_t2_no_true_claim_loses_support_and_wrong_figures_stay_out():
    from apps.knowledge.verification_sources import build_support_evidence
    full = "\n\n".join(_page_text(n) for n in range(1, PAGES + 1))
    att = _att("a1", full)
    segments = [_ev(_page_text(n), chunk_id=f"s{n}", attachment_id="a1") for n in range(1, 17)]
    support = build_support_evidence([att], retrieved=segments, kept=segments)
    assert len(support.evidence) == PAGES          # a row with no segments is split into paragraphs
    claims = [_page_text(n) for n in range(1, PAGES + 1)]
    lost_before = [c for c in claims if verify(c, evidence=segments, emit_counters=False).unsupported]
    lost_after = [c for c in claims if verify(c, evidence=segments, support_evidence=support.evidence,
                                              emit_counters=False).unsupported]
    assert len(lost_before) == PAGES - 16          # the defect, as measured
    assert lost_after == []                        # fixed
    wrong = [c.replace("Rs 7,450", "Rs 7,451").replace("month ", "month 9") for c in claims]
    accepted = [w for w in wrong if not verify(w, evidence=segments, support_evidence=support.evidence,
                                               emit_counters=False).unsupported]
    whole = [_ev(full, title="lease.pdf")]
    accepted_pre_g2 = [w for w in wrong if not verify(w, evidence=whole, emit_counters=False).unsupported]
    assert accepted == accepted_pre_g2 == []       # precision is the pre-G2 precision, and here nothing slips


# ---- T3 / T4: caps, disclosure, status ------------------------------------------------------------------------------

def test_t3_document_cap_boundary_at_the_configured_limit():
    from apps.knowledge.verification_sources import build_support_evidence
    at = _att("ok", "x" * 1_000_000, "at-limit.pdf")
    over = _att("big", "y" * 1_000_001, "over-limit.pdf")
    s = build_support_evidence([at], retrieved=[], kept=[])
    assert [e.attachment_id for e in s.evidence] == ["ok"] and s.limited == []
    s = build_support_evidence([over], retrieved=[], kept=[])
    assert s.evidence == []
    assert len(s.limited) == 1 and "over-limit.pdf" in s.limited[0] and "1,000,000" in s.limited[0]


def test_t3b_a_limited_document_downgrades_pass_but_never_lifts_block():
    note = "Verification limited: big.pdf exceeds the checkable size."
    clean = verify("Revenue is 12 lakh.", evidence=[_ev("Revenue is 12 lakh this year.")], emit_counters=False)
    assert clean.status == "PASS"
    marked = verify("Revenue is 12 lakh.", evidence=[_ev("Revenue is 12 lakh this year.")],
                    support_limited=[note], emit_counters=False)
    assert marked.status == "PASS_WITH_DISCLOSURES" and note in marked.notes
    blocked = verify("Revenue is 99 lakh. Margin is 77 percent.", evidence=[_ev("Revenue is 12 lakh.")],
                     support_limited=[note], emit_counters=False)
    assert blocked.status == "BLOCK"


@pytest.mark.django_db
@override_settings(VERIFY_FULLTEXT_DOC_MAX_CHARS=100)
def test_t3c_the_founder_is_told_when_a_document_was_too_large(user, monkeypatch):
    # The `unsupported` assertion now reads the checker's own result (DEF-009-C: a blocked answer's event carries no
    # answer text); the warning and its note are still checked on the events the founder's browser receives.
    results = _checker_results(monkeypatch)
    att = _upload(user, "lease.pdf", _lease_pdf())
    events = _run(user, CLAIM, [att])
    warnings = [d for e, d in events if e == "warning" and d.get("code") == "verification_limited"]
    assert len(warnings) == 1 and "lease.pdf" in warnings[0]["message"]
    stage = _answer_stage(events)
    assert warnings[0]["message"] in stage["notes"]
    assert results[-1]["unsupported"] == [CLAIM]   # past the cap the segments are what was checked, and it says so


def test_t4_total_cap_order_and_no_truncation():
    from apps.knowledge.verification_sources import build_support_evidence
    a = _att("a", "a" * 900_000, "a.pdf")
    b = _att("b", "b" * 900_000, "b.pdf")
    c = _att("c", "c" * 900_000, "c.pdf")
    retrieved = ([_ev("x", attachment_id="c", chunk_id=f"c{i}") for i in range(3)]
                 + [_ev("x", attachment_id="b", chunk_id=f"b{i}") for i in range(2)]
                 + [_ev("x", attachment_id="a", chunk_id="a0")])
    s = build_support_evidence([a, b, c], retrieved=retrieved, kept=retrieved)
    assert [e.attachment_id for e in s.evidence] == ["c", "b"]      # most retrieved segments first
    assert all(len(e.text) == 900_000 for e in s.evidence)            # never truncated
    assert len(s.limited) == 1 and "a.pdf" in s.limited[0] and "2,000,000" in s.limited[0]


# ---- T5 / T6: citations and Rule 2 are unchanged --------------------------------------------------------------------

def test_t5_citation_precision_still_judges_the_cited_segment():
    seg = _ev("Clause 3. Bay 3 signage follows the standard layout.")
    full = _ev("Clause 28. The lift maintenance charge is Rs 7,450 per quarter.", title="lease.pdf")
    v = verify("The lift maintenance charge is Rs 7,450 per quarter [1].", evidence=[seg],
               support_evidence=[full], emit_counters=False)
    assert v.unsupported == []
    assert v.sentences[0].citation_supported is False
    assert v.citation_precision == 0.0


def test_t6_rule2_on_topic_test_reads_the_segments_only(caplog):
    seg = _ev("Clause 3. Bay 3 signage follows the standard layout.")
    full = _ev("Footfall conversion for the kiosk pilot reaches 9 percent in the base case.", title="plan.pdf")
    answer = "[ASSUMPTION] Footfall conversion for the kiosk pilot reaches 12 percent."
    with caplog.at_level(logging.INFO, logger="salaar.guardrails"):
        v = verify(answer, evidence=[seg], support_evidence=[full])
    rec = [r for r in caplog.records if getattr(r, "event", "") == "output_verification"][-1]
    assert rec.tag_exemption_kept_offtopic == 1 and rec.tag_exemption_removed == 0
    assert v.checked == 0 and v.unsupported == []


# ---- T8 / T9: what is eligible ---------------------------------------------------------------------------------------

def test_t8_knowledge_base_evidence_is_never_expanded():
    from apps.knowledge.verification_sources import build_support_evidence
    kb = _ev("KB chunk text", title="KB doc", attachment_id="")
    s = build_support_evidence([], retrieved=[], kept=[kb])
    assert s.evidence == [] and s.limited == []


def test_t9_applicability_rejection_is_respected_and_unretrieved_attachments_count():
    from apps.knowledge.verification_sources import build_support_evidence
    rejected = _att("r", "rejected text", "rejected.pdf")
    unretrieved = _att("u", "never retrieved text", "unretrieved.pdf")
    kept_att = _att("k", "kept text", "kept.pdf")
    retrieved = [_ev("r1", attachment_id="r", chunk_id="r1"), _ev("k1", attachment_id="k", chunk_id="k1")]
    kept = [retrieved[1]]
    s = build_support_evidence([rejected, unretrieved, kept_att], retrieved=retrieved, kept=kept)
    assert sorted(e.attachment_id for e in s.evidence) == ["k", "u"]


# ---- T10: the prompt is unchanged -----------------------------------------------------------------------------------

@pytest.mark.django_db
def test_t10_the_prompt_still_gets_only_the_retrieved_segments(user, monkeypatch):
    att = _upload(user, "lease.pdf", _lease_pdf())
    captured = []
    _run(user, CLAIM, [att], monkeypatch=monkeypatch, capture=captured)
    assert captured, "build_messages was not called"
    prompt_evidence = captured[-1]
    assert prompt_evidence and all(e.chunk_id.startswith(f"att-{att.id}-seg-") for e in prompt_evidence)
    assert len(prompt_evidence) <= 16


# ---- T11 / T12: per-call tokenising changes no verdict, and tokenises once -------------------------------------------

def _oracle_supported(sentence, sources, min_overlap=0.34):
    body = O._CITATION.sub(" ", sentence)
    return bool(sources) and any(O._supports(body, s, min_overlap) for s in sources)


def test_t11_cached_verdicts_match_the_uncached_rule_on_seeded_pairs(monkeypatch):
    # The oracle is the raw-digit rule; DEF-CC-029's normalised-figure lift (SIGN-49) is tested on its own, so it is
    # off here: this test proves the cached rule equals the uncached one.
    monkeypatch.setattr(O, "NORMALISED_FIGURE_MATCH", False)
    rng = random.Random(24)
    vocab = ("revenue cost rent deposit margin kiosk pilot lease bay clause lakh crore month quarter "
             "budget staff hiring growth market city store unit price order").split()
    for _ in range(200):
        sources = [" ".join(rng.choice(vocab) + (f" {rng.randint(1, 60)}" if rng.random() < 0.3 else "")
                            for _ in range(rng.randint(5, 60))) for _ in range(rng.randint(1, 4))]
        support = [" ".join(rng.choice(vocab) for _ in range(rng.randint(20, 200)))
                   + f" {rng.randint(1, 60)}" for _ in range(rng.randint(0, 2))]
        answer = " ".join(f"The {rng.choice(vocab)} {rng.choice(vocab)} is {rng.randint(1, 60)} "
                          f"{rng.choice(vocab)}." for _ in range(rng.randint(1, 8)))
        v = verify(answer, evidence=[_ev(s, title="") for s in sources],
                   support_evidence=[_ev(s, title="") for s in support], emit_counters=False)
        for check in v.sentences:
            assert check.supported == _oracle_supported(check.sentence, sources + support), check.sentence


def test_t12_each_source_is_tokenised_once_per_call(monkeypatch):
    calls = {"n": 0}
    real = O._content_terms

    def counting(text):
        calls["n"] += 1
        return real(text)
    monkeypatch.setattr(O, "_content_terms", counting)
    sources = [_ev(f"Source {i} lists clause costs for bays and units.") for i in range(3)]
    answer = " ".join(f"Clause {n} costs Rs {100 + n} per bay." for n in range(50))
    v = verify(answer, evidence=sources, emit_counters=False)
    assert v.checked == 50
    assert calls["n"] <= len(sources) + 50, calls["n"]


# ---- T13 / T14 / T15: every segment, not the whole text (spec §11, owner decision 2026-11-12) ------------------------

def _paged(pages):
    """An attachment whose segments are pages, as the extractor stores a PDF."""
    segments = [{"text": text, "page": n, "method": "pdf"} for n, text in pages.items()]
    return SimpleNamespace(id="p", filename="lease.pdf", is_image=False, segments=segments,
                           extracted_text="\n\n".join(f"[page {n}] {t}" for n, t in pages.items()))


def test_t13_a_figure_found_only_elsewhere_in_the_document_stays_unsupported():
    from apps.knowledge.verification_sources import build_support_evidence
    att = _paged({3: "Clause 3. Bay 3 signage follows the standard layout.",
                  5: "Clause 5. The lift maintenance charge is Rs 7,450 per quarter.",
                  9: "Clause 9. Visitor parking costs 7,451 rupees annually."})
    retrieved = [_ev(att.segments[0]["text"], attachment_id="p", chunk_id="att-p-seg-0")]
    support = build_support_evidence([att], retrieved=retrieved, kept=retrieved)
    assert len(support.evidence) == 3 and all(e.attachment_id == "p" for e in support.evidence)
    assert verify(CLAIM, evidence=retrieved, support_evidence=support.evidence, emit_counters=False).unsupported == []
    assert verify(WRONG, evidence=retrieved, support_evidence=support.evidence,
                  emit_counters=False).unsupported == [WRONG]
    whole = [_ev(att.extracted_text, title="lease.pdf")]
    assert verify(WRONG, evidence=whole, emit_counters=False).unsupported == []   # why not the whole text


def test_t14_known_limit_a_claim_combining_two_pages_is_unsupported():
    """Recorded limit, not a goal: measured 2026-11-12, the committed segment retrieval (7ceec4b) already fails this
    even when both pages are retrieved; only the pre-G2 whole text supported it. A fix belongs with DEF-CC-025."""
    from apps.knowledge.verification_sources import build_support_evidence
    att = _paged({2: "Clause 2. Monthly rent is Rs 18,000, payable by the 5th of each month.",
                  3: "Clause 3. Monthly maintenance is Rs 2,500, payable with the rent."})
    support = build_support_evidence([att], retrieved=[], kept=[])
    both = "Monthly rent is Rs 18,000 and monthly maintenance is Rs 2,500."
    assert verify("Monthly rent is Rs 18,000.", evidence=[], support_evidence=support.evidence,
                  emit_counters=False).unsupported == []
    assert verify(both, evidence=[], support_evidence=support.evidence, emit_counters=False).unsupported == [both]


def test_t15_every_segment_stays_fast_at_scale():
    """200,000 characters in 500 segments, a 200-sentence answer: measured 128 ms on the dev machine (2026-11-12);
    the bound leaves 15x headroom so the test does not flake."""
    import time
    from apps.knowledge.verification_sources import build_support_evidence
    rng = random.Random(15)
    vocab = ("revenue cost rent deposit margin kiosk pilot lease bay clause lakh crore month quarter budget staff "
             "hiring growth market city store unit price order supplier invoice payment schedule").split()
    pages = {n: " ".join(rng.choice(vocab) + (f" {rng.randint(1, 99_999)}" if rng.random() < 0.2 else "")
                         for _ in range(60))[:400] for n in range(1, 501)}
    support = build_support_evidence([_paged(pages)], retrieved=[], kept=[])
    assert len(support.evidence) == 500
    answer = " ".join(f"The {rng.choice(vocab)} {rng.choice(vocab)} is {rng.randint(1, 99_999)} "
                      f"{rng.choice(vocab)}." for _ in range(200))
    start = time.perf_counter()
    v = verify(answer, evidence=[], support_evidence=support.evidence, emit_counters=False)
    elapsed_ms = (time.perf_counter() - start) * 1000
    assert v.checked == 200
    assert elapsed_ms < 2000, elapsed_ms

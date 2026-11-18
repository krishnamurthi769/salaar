"""Tests for Phase 3 multi-attachment segment retrieval and cross-document synthesis."""
import pytest
from unittest.mock import MagicMock

from apps.conversations.models import ConversationAttachment
from apps.knowledge.attachment_retrieval import (
    retrieve_attachment_segments,
    build_multi_document_context,
)


def _make_attachment(att_id: str, filename: str, segments: list[dict], extracted_text: str = "") -> MagicMock:
    att = MagicMock(spec=ConversationAttachment)
    att.id = att_id
    att.filename = filename
    att.is_image = False
    att.segments = segments
    att.extracted_text = extracted_text or "\n\n".join(s.get("text", "") for s in segments)
    return att


def test_single_document_segment_retrieval():
    segments = [
        {"text": "Executive summary of the cloud kitchen proposal.", "page": 1, "section": "Summary"},
        {"text": "Projected equipment capital outlay is ₹2,50,000.", "page": 2, "section": "Budget"},
        {"text": "Regulatory filings required under FSSAI Order 2026.", "page": 3, "section": "Legal"},
    ]
    att = _make_attachment("att-1", "Proposal.pdf", segments)

    evidence = retrieve_attachment_segments([att], query="What is the equipment budget?")
    assert len(evidence) >= 1
    top = evidence[0]
    assert "₹2,50,000" in top.text
    assert top.title == "Proposal.pdf · page 2"
    assert top.source == "Attachment: Proposal.pdf"
    assert top.source_ref == "Proposal.pdf · page 2"


def test_multi_document_cross_comparison_retrieval():
    """Comparative queries must pull balanced evidence across different uploaded files."""
    doc1_segments = [
        {"text": "Plan A initial capital requirement is ₹5,00,000.", "page": 1, "section": "Plan A Overview"},
        {"text": "Plan A marketing allocation is ₹1,00,000 (20%).", "page": 2, "section": "Plan A Marketing"},
    ]
    doc2_segments = [
        {"text": "Plan B requires ₹7,50,000 due to advanced ovens.", "sheet": "CapEx", "cell_range": "A2:C2"},
        {"text": "Plan B allocates ₹50,000 (6.67%) for digital ads.", "sheet": "Marketing", "cell_range": "B5:D5"},
    ]

    att1 = _make_attachment("att-1", "Plan_A.pdf", doc1_segments)
    att2 = _make_attachment("att-2", "Plan_B.xlsx", doc2_segments)

    # Query comparing the two plans
    evidence = retrieve_attachment_segments([att1, att2], query="Compare the budget and marketing allocation between Plan A and Plan B")
    assert len(evidence) >= 2

    sources_represented = {ev.source for ev in evidence}
    assert "Attachment: Plan_A.pdf" in sources_represented
    assert "Attachment: Plan_B.xlsx" in sources_represented

    titles = [ev.title for ev in evidence]
    assert any("Plan_A.pdf · page" in t for t in titles)
    assert any("Plan_B.xlsx ·" in t for t in titles)


def test_segment_deduplication():
    """Identical repeated segments within the same document are deduplicated."""
    segments = [
        {"text": "Standard legal disclaimer: Confidential business draft.", "page": 1},
        {"text": "Quarterly target revenue is ₹15 lakh.", "page": 1},
        {"text": "Standard legal disclaimer: Confidential business draft.", "page": 2},
    ]
    att = _make_attachment("att-1", "Report.pdf", segments)

    evidence = retrieve_attachment_segments([att], query="Confidential disclaimer and target revenue", top_k=10)
    disclaimer_count = sum(1 for ev in evidence if "Standard legal disclaimer" in ev.text)
    assert disclaimer_count == 1


def test_budget_cap_prevents_context_overflow():
    """Retrieval stops accumulating when max_words_budget is reached."""
    large_segments = [
        {"text": " ".join(["word"] * 200), "page": i}
        for i in range(1, 20)
    ]
    att = _make_attachment("att-1", "Large.pdf", large_segments)

    # Set budget to 500 words
    evidence = retrieve_attachment_segments([att], query="word", top_k=20, max_words_budget=500)
    total_words = sum(len(ev.text.split()) for ev in evidence)
    assert total_words <= 600
    assert len(evidence) < 19


def test_build_multi_document_context_formatting():
    """Checks the synthesis prompt context layout for multi-document LLM queries."""
    from apps.knowledge.retrieval import Evidence
    ev1 = Evidence(
        chunk_id="att-1-seg-0",
        document_id="att-1",
        title="Doc1.pdf · page 4",
        source="Attachment: Doc1.pdf",
        source_ref="Doc1.pdf · page 4",
        source_date=None,
        score=2.5,
        text="Monthly burn is ₹40,000.",
    )
    ev2 = Evidence(
        chunk_id="att-2-seg-1",
        document_id="att-2",
        title="Doc2.xlsx · P&L!B2:D2",
        source="Attachment: Doc2.xlsx",
        source_ref="Doc2.xlsx · P&L!B2:D2",
        source_date=None,
        score=2.0,
        text="Monthly burn is ₹65,000.",
    )

    context = build_multi_document_context([ev1, ev2], query="compare monthly burn")
    assert "### STRUCTURED EVIDENCE FROM ATTACHED DOCUMENTS:" in context
    assert "#### Attachment: Doc1.pdf" in context
    assert "- Excerpts from: Doc1.pdf · page 4" in context
    assert "#### Attachment: Doc2.xlsx" in context
    assert "- Excerpts from: Doc2.xlsx · P&L!B2:D2" in context
    # DEF-CC-037 (SIGN-18): the excerpts' text reaches the model once, as COMPANY CONTEXT; never copied here too.
    assert "Monthly burn is" not in context
    assert "MULTI-DOCUMENT SYNTHESIS INSTRUCTIONS:" in context
    assert "highlight differences and contradictions" in context

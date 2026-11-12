"""Phase 2 — format-aware extraction with structured provenance.

Every supported document format must yield located segments: a PDF page, a slide, a
sheet + cell range, a section heading. Provenance is never fabricated — a scanned page is
flagged needs_ocr with empty text, not guessed. extract_text (the Knowledge Centre's
contract) must stay byte-identical.
"""
import io

import pytest

from apps.knowledge.extract import UnsupportedDocumentType, extract_text
from apps.knowledge.segments import Segment, extract_segments


# --------------------------------------------------------------- text / markdown
def test_text_segments_track_section_and_offsets():
    raw = b"# Financial Plan\n\nMonthly burn is 45,000.\n\nRent is 80,000 per month."
    ex = extract_segments("plan.md", raw)
    bodies = [s.text for s in ex.segments]
    assert "Monthly burn is 45,000." in bodies
    burn = next(s for s in ex.segments if "burn" in s.text)
    assert burn.section == "Financial Plan"          # cites its heading
    assert burn.char_start is not None and burn.char_end > burn.char_start
    assert burn.method == "text"


# --------------------------------------------------------------- csv rows
def test_csv_segments_are_per_row_with_location():
    raw = b"Month,Orders,Revenue\nM1,500,150000\nM2,600,180000\n"
    ex = extract_segments("revenue.csv", raw)
    assert ex.method == "csv"
    m2 = next(s for s in ex.segments if "M2" in s.text)
    assert m2.row == 3 and m2.sheet == "revenue" and m2.cell_range == "R3"


# --------------------------------------------------------------- xlsx cells
def test_xlsx_segments_carry_sheet_and_cell_range():
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Revenue"
    ws.append(["Month", "Orders", "Revenue"])
    ws.append(["M1", 500, 150000])
    hidden = wb.create_sheet("Secret")
    hidden.sheet_state = "hidden"
    hidden.append(["Margin", 18])
    buf = io.BytesIO()
    wb.save(buf)

    ex = extract_segments("model.xlsx", buf.getvalue())
    row = next(s for s in ex.segments if "150000" in s.text)
    assert row.sheet == "Revenue"
    assert row.cell_range == "A2:C2" and row.row == 2
    assert row.location_label() == "Revenue!A2:C2"
    assert any("[Hidden Sheet]" in (s.sheet or "") for s in ex.segments)


# --------------------------------------------------------------- pdf pages + scanned
def test_pdf_segments_have_page_numbers_and_flag_scanned():
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(100, 750, "Launch budget is 7 lakh rupees for the Yadgir pilot.")
    c.showPage()
    c.showPage()   # a second, blank page == no text layer (stands in for a scan)
    c.save()

    ex = extract_segments("business-plan.pdf", buf.getvalue())
    assert ex.method == "pdf"
    p1 = ex.segments[0]
    assert p1.page == 1 and "Launch budget" in p1.text and p1.method == "pdf_text"
    p2 = ex.segments[1]
    assert p2.page == 2 and p2.needs_ocr is True and p2.text == "" and p2.confidence == 0.0
    assert ex.needs_ocr is True
    # No fabricated page content for the scanned page.
    assert "[no extractable text]" in ex.text


# --------------------------------------------------------------- docx sections
def test_docx_segments_carry_section_heading():
    import docx
    d = docx.Document()
    d.add_heading("Financial Plan", level=1)
    d.add_paragraph("Monthly burn is 45,000.")
    buf = io.BytesIO()
    d.save(buf)

    ex = extract_segments("plan.docx", buf.getvalue())
    body = next(s for s in ex.segments if "burn" in s.text)
    assert body.section == "Financial Plan" and body.method == "docx"


# --------------------------------------------------------------- pptx slides
def test_pptx_segments_have_slide_numbers_and_title():
    from pptx import Presentation
    p = Presentation()
    slide = p.slides.add_slide(p.slide_layouts[5])   # title-only layout
    slide.shapes.title.text = "Market Opportunity"
    buf = io.BytesIO()
    p.save(buf)

    ex = extract_segments("deck.pptx", buf.getvalue())
    s1 = ex.segments[0]
    assert s1.slide == 1 and s1.section == "Market Opportunity"
    assert s1.location_label() == "slide 1"


# --------------------------------------------------------------- code
def test_code_is_a_single_segment():
    ex = extract_segments("runway.py", b"def runway(cash, burn):\n    return cash / burn\n")
    assert len(ex.segments) == 1 and ex.segments[0].method == "code"
    assert "1 | def runway" in ex.segments[0].text


# --------------------------------------------------------------- boundaries
def test_images_are_rejected_here():
    with pytest.raises(UnsupportedDocumentType):
        extract_segments("photo.png", b"\x89PNG\r\n\x1a\n")


def test_unsupported_type_raises():
    with pytest.raises(UnsupportedDocumentType):
        extract_segments("audio.xyz", b"\x00\x01")


# --------------------------------------------------------------- back-compat guard
def test_extract_text_contract_is_unchanged():
    # The Knowledge Centre depends on this exact output; Phase 2 must not alter it.
    assert extract_text("notes.md", b"# Title\n\nBody text") == "# Title\n\nBody text"


def test_location_label_never_fabricated_for_pageless_text():
    seg = Segment(text="plain prose", index=0, method="text")
    assert seg.location_label() == ""     # no page/sheet/slide invented

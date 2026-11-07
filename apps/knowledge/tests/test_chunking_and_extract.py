import pytest

from apps.knowledge.chunking import chunk_text
from apps.knowledge.extract import UnsupportedDocumentType, extract_text


def test_chunks_respect_the_size_limit_and_overlap():
    text = "\n\n".join(f"Paragraph {i} " + "word " * 60 for i in range(6))
    drafts = chunk_text(text, max_chars=400, overlap_chars=100)
    assert len(drafts) > 1
    assert all(len(d.text) <= 520 for d in drafts), "chunks should stay near the limit"
    assert [d.ordinal for d in drafts] == list(range(len(drafts)))


def test_a_short_document_is_one_chunk():
    drafts = chunk_text("A single short sentence.", max_chars=500, overlap_chars=50)
    assert len(drafts) == 1 and drafts[0].text == "A single short sentence."


def test_empty_text_yields_no_chunks():
    assert chunk_text("   \n\n  ", max_chars=100, overlap_chars=10) == []


def test_text_files_extract():
    assert extract_text("notes.md", b"# Title\n\nBody text") == "# Title\n\nBody text"


def test_unsupported_type_raises():
    with pytest.raises(UnsupportedDocumentType):
        extract_text("audio.xyz", b"\x00\x01")


def test_xlsx_multi_sheet_extract():
    import io
    import openpyxl
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Revenue"
    ws1.append(["Month", "Orders", "Revenue"])
    ws1.append(["M1", 500, 150000])

    ws2 = wb.create_sheet(title="Expenses")
    ws2.append(["Category", "Amount"])
    ws2.append(["Rent", 60000])

    buf = io.BytesIO()
    wb.save(buf)
    content = extract_text("cloud_kitchen_model.xlsx", buf.getvalue())
    assert "--- Sheet: Revenue" in content
    assert "Month | Orders | Revenue" in content
    assert "M1 | 500 | 150000" in content
    assert "--- Sheet: Expenses" in content
    assert "Rent | 60000" in content


def test_image_metadata_extract():
    import io
    from PIL import Image
    from apps.knowledge.extract import _image
    img = Image.new("RGB", (300, 200), color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    content = _image(buf.getvalue())
    assert "Image Attachment: PNG" in content
    assert "300x200" in content


def test_source_code_extract():
    code_bytes = b"def calculate_runway(cash, burn):\n    return cash / burn\n"
    content = extract_text("runway.py", code_bytes)
    assert "1 | def calculate_runway" in content
    assert "2 |     return cash / burn" in content


def test_xlsx_hidden_sheets_and_dates():
    import io
    import openpyxl
    from datetime import date
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Public"
    ws1.append(["Date", "Amount"])
    ws1.append([date(2026, 11, 5), 50000])

    ws_hidden = wb.create_sheet(title="Confidential_Internal")
    ws_hidden.sheet_state = "hidden"
    ws_hidden.append(["Key", "Val"])
    ws_hidden.append(["Margin", None])

    buf = io.BytesIO()
    wb.save(buf)
    content = extract_text("financials.xlsx", buf.getvalue())
    assert "--- Sheet: Public" in content
    assert "2026-11-05" in content
    assert "--- Sheet: Confidential_Internal [Hidden Sheet]" in content
    assert "Margin | —" in content


def test_malicious_executable_rejected():
    from apps.knowledge.extract import MaliciousFileRejected

    # 1. Prohibited extension
    with pytest.raises(MaliciousFileRejected):
        extract_text("malware.exe", b"plain text payload")

    # 2. Executable binary signature disguised as pdf
    with pytest.raises(MaliciousFileRejected):
        extract_text("invoice.pdf", b"MZ\x90\x00\x03\x00\x00\x00")

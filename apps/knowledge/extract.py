"""Turn an uploaded file into plain text.

Extractors are registered by extension. Adding PDF/DOCX/XLSX support is a matter
of registering another extractor, not changing the ingestion pipeline.
"""
from __future__ import annotations

import io
from pathlib import Path

#: Everything we can read text out of.
SUPPORTED = (
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".log",
    ".html", ".htm", ".xml", ".yaml", ".yml", ".rtf",
    ".pdf", ".docx", ".pptx", ".xlsx",
    ".py", ".js", ".ts", ".tsx", ".jsx", ".sql", ".css", ".sh",
)

PROHIBITED_EXTENSIONS = (
    ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".dll", ".so", ".bin",
    ".com", ".msi", ".scr", ".pif", ".application", ".gadget",
)


class UnsupportedDocumentType(Exception):
    pass


class MaliciousFileRejected(UnsupportedDocumentType):
    pass


def validate_file_security(filename: str, data: bytes, max_bytes: int = 25 * 1024 * 1024) -> None:
    """Enforce strict file security, magic bytes checking, and executable rejection."""
    lower = filename.lower()
    for ext in PROHIBITED_EXTENSIONS:
        if lower.endswith(ext):
            raise MaliciousFileRejected(
                f"Security violation: Executable or script extension '{ext}' is prohibited."
            )

    if len(data) > max_bytes:
        raise UnsupportedDocumentType(
            f"File '{filename}' exceeds the maximum allowed size of 25MB."
        )

    # Magic bytes verification
    if data.startswith(b"MZ") or data.startswith(b"\x7fELF") or data.startswith(b"\xca\xfe\xba\xbe"):
        raise MaliciousFileRejected(
            f"Security violation: Executable binary signature detected in '{filename}'."
        )


def _markup(data: bytes) -> str:
    """Strip tags from HTML or XML, so the tags do not become chunks.

    A saved web page or an exported note is mostly markup; indexing it raw would fill the
    corpus with `<div class="...">` and drown the actual prose.
    """
    import re

    text = data.decode("utf-8", errors="replace")
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;?", " ", text)
    return re.sub(r"\s{3,}", "\n\n", text).strip()


def _text(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


def _code(data: bytes) -> str:
    """Extract source code with line preservation for technical analysis."""
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    numbered = [f"{i:4d} | {line}" for i, line in enumerate(lines, start=1)]
    return "\n".join(numbered)


def _pdf(data: bytes) -> str:
    """Extract PDF pages with explicit page-level citations and scanned PDF detection."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise UnsupportedDocumentType("PDF support requires the 'pypdf' package.") from exc
    reader = PdfReader(io.BytesIO(data))
    pages_text = []
    total_chars = 0
    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        total_chars += len(txt)
        pages_text.append(f"--- Page {idx} ---\n{txt}" if txt else f"--- Page {idx} ---\n[No text layer]")

    if total_chars < 15 and len(reader.pages) > 0:
        return (
            f"[Scanned PDF detected ({len(reader.pages)} pages). Scanned imagery lacks embedded text. "
            f"Optical Character Recognition requires external OCR service.]\n\n"
            + "\n\n".join(pages_text)
        )
    return "\n\n".join(pages_text)


def _pptx(data: bytes) -> str:
    """Every slide's text, plus the speaker notes — the notes are usually the argument."""
    try:
        from pptx import Presentation  # python-pptx
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise UnsupportedDocumentType(
            "PowerPoint support requires the 'python-pptx' package."
        ) from exc

    deck = Presentation(io.BytesIO(data))
    out: list[str] = []
    for number, slide in enumerate(deck.slides, start=1):
        out.append(f"--- Slide {number} ---")
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                text = shape.text_frame.text.strip()
                if text:
                    out.append(text)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    cells = [cell.text.strip() for cell in row.cells]
                    if any(cells):
                        out.append(" | ".join(cells))
        notes = getattr(slide, "notes_slide", None)
        note_text = notes.notes_text_frame.text.strip() if notes else ""
        if note_text:
            out.append(f"[notes] {note_text}")
    return "\n".join(out)


def _docx(data: bytes) -> str:
    try:
        import docx  # python-docx
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise UnsupportedDocumentType("DOCX support requires the 'python-docx' package.") from exc
    document = docx.Document(io.BytesIO(data))
    return "\n".join(paragraph.text for paragraph in document.paragraphs)


def _xlsx(data: bytes) -> str:
    """Extract all sheets, rows, dates, formulas and structured cells from an Excel workbook."""
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise UnsupportedDocumentType("Excel support requires the 'openpyxl' package.") from exc
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    out: list[str] = []
    for sheet_name in wb.sheetnames:
        sheet = wb[sheet_name]
        is_hidden = getattr(sheet, "sheet_state", "visible") == "hidden"
        hidden_tag = " [Hidden Sheet]" if is_hidden else ""
        rows_data = []
        for row in sheet.iter_rows(values_only=True):
            if any(cell is not None and str(cell).strip() != "" for cell in row):
                cells = []
                for c in row:
                    if c is None or str(c).strip() == "":
                        cells.append("—")
                    elif hasattr(c, "strftime"):
                        cells.append(c.strftime("%Y-%m-%d"))
                    else:
                        cells.append(str(c).strip())
                rows_data.append(" | ".join(cells))
        if rows_data:
            out.append(f"--- Sheet: {sheet_name}{hidden_tag} ({len(rows_data)} rows) ---")
            out.extend(rows_data)
    wb.close()
    return "\n".join(out)


def _image(data: bytes) -> str:
    """Extract image metadata and prepare for vision multimodal interpretation."""
    try:
        from PIL import Image
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise UnsupportedDocumentType("Image processing requires the 'Pillow' package.") from exc
    img = Image.open(io.BytesIO(data))
    return f"[Image Attachment: {img.format or 'Image'}, dimensions: {img.width}x{img.height} pixels, color mode: {img.mode}]"


_EXTRACTORS = {
    ".txt": _text, ".md": _text, ".markdown": _text, ".csv": _text, ".tsv": _text,
    ".json": _text, ".log": _text, ".yaml": _text, ".yml": _text, ".rtf": _text,
    ".html": _markup, ".htm": _markup, ".xml": _markup,
    ".pdf": _pdf, ".docx": _docx, ".pptx": _pptx, ".xlsx": _xlsx,
    ".py": _code, ".js": _code, ".ts": _code, ".tsx": _code, ".jsx": _code,
    ".sql": _code, ".css": _code, ".sh": _code,
}


#: Suffixes we recognise as a picture. We cannot read these yet, and saying so plainly is
#: better than calling them unreadable, which is not true.
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".heic")


def extract_text(filename: str, data: bytes) -> str:
    # 1. Enforce strict file security and signature checking
    validate_file_security(filename, data)

    lowered = filename.lower()
    for suffix, extractor in _EXTRACTORS.items():
        if lowered.endswith(suffix):
            return extractor(data).strip()

    actual = Path(filename).suffix.lower()
    if actual in IMAGE_SUFFIXES:
        raise UnsupportedDocumentType(
            f"I can see {actual} is an image but I cannot read pictures yet. Paste the "
            f"text from it and I will use that — or connect a vision model and I will read "
            f"it directly."
        )
    raise UnsupportedDocumentType(
        f"I cannot read {actual or 'that file type'}. I can read "
        f"{', '.join(sorted(SUPPORTED))}. If it is a scan or a photo, paste the text "
        f"instead and I will use that."
    )

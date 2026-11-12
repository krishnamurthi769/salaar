"""Format-aware extraction with structured provenance.

`extract_text` (in extract.py) answers "what does this file say" as one string, and the
Knowledge Centre depends on its exact output — this module does not touch it.

`extract_segments` answers the harder question a citation needs: *where* did each piece
come from. It returns a list of :class:`Segment`, each carrying its own location — a PDF
page, a slide, a sheet and cell range, a document section — so the answer can later cite
"Business-Plan.pdf, page 4" instead of a filename alone, and never invent a page number
for a format that has none.

Design rules (from the Phase 2 contract):
  * One shared representation for every format (:class:`Segment`).
  * Provenance is preserved, never fabricated — a scanned page with no text layer is
    marked ``needs_ocr`` with empty text and zero confidence, not guessed at.
  * Images are NOT handled here; they go through the vision path. Passing an image here
    raises, same as the text extractor.
  * Security validation (executable/oversize rejection) is shared with extract.py.
"""
from __future__ import annotations

import csv
import io
from dataclasses import asdict, dataclass, field
from pathlib import Path

from apps.knowledge.extract import (
    IMAGE_SUFFIXES,
    UnsupportedDocumentType,
    _code,
    _markup,
    validate_file_security,
)

# Extension → handling class.
_TABULAR = {".csv": ",", ".tsv": "\t"}
_CODE = {".py", ".js", ".ts", ".tsx", ".jsx", ".sql", ".css", ".sh"}
_MARKUP = {".html", ".htm", ".xml"}
_TEXTLIKE = {".txt", ".md", ".markdown", ".json", ".log", ".yaml", ".yml", ".rtf"}


@dataclass
class Segment:
    """One located piece of an extracted document.

    Only the location fields relevant to the format are set; the rest stay ``None`` so a
    citation never claims, say, a slide number for a spreadsheet.
    """

    text: str
    index: int                       # ordinal within the document (0-based)
    method: str                      # how it was read: text|markup|code|pdf_text|pdf_ocr_needed|docx|pptx|xlsx|csv
    page: int | None = None          # PDF page (1-based)
    slide: int | None = None         # PPTX slide (1-based)
    sheet: str | None = None         # XLSX sheet / CSV table name
    cell_range: str | None = None    # XLSX cell range, e.g. "A2:C2"
    row: int | None = None           # XLSX / CSV row (1-based)
    section: str | None = None       # DOCX / Markdown heading the text sits under
    char_start: int | None = None    # offset into the source text, when meaningful
    char_end: int | None = None
    confidence: float = 1.0          # 0..1; low/zero when the text could not be read (scanned)
    needs_ocr: bool = False

    def location_label(self) -> str:
        """A short, human 'where' for a citation card — never fabricated."""
        if self.page is not None:
            return f"page {self.page}"
        if self.slide is not None:
            return f"slide {self.slide}"
        if self.sheet is not None and self.cell_range:
            return f"{self.sheet}!{self.cell_range}"
        if self.sheet is not None and self.row is not None:
            return f"{self.sheet} row {self.row}"
        if self.sheet is not None:
            return self.sheet
        if self.section:
            return self.section
        return ""

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Extraction:
    """The full result: every segment, plus the metadata a provenance record needs."""

    filename: str
    mime: str
    method: str
    segments: list[Segment] = field(default_factory=list)

    @property
    def text(self) -> str:
        """A readable blob for evidence/back-compat: each segment prefixed with its location."""
        parts = []
        for seg in self.segments:
            label = seg.location_label()
            body = seg.text if seg.text else ("[no extractable text]" if seg.needs_ocr else "")
            parts.append(f"[{label}] {body}".strip() if label else body)
        return "\n\n".join(p for p in parts if p).strip()

    def segments_json(self) -> list[dict]:
        return [s.as_dict() for s in self.segments]

    @property
    def needs_ocr(self) -> bool:
        return any(s.needs_ocr for s in self.segments)


# --------------------------------------------------------------- per-format readers
def _paragraphs(raw: str):
    """Yield (text, char_start, char_end) for blank-line-separated paragraphs."""
    pos = 0
    for block in raw.split("\n\n"):
        start = raw.find(block, pos)
        if start < 0:
            start = pos
        stripped = block.strip()
        if stripped:
            yield stripped, start, start + len(block)
        pos = start + len(block)


def _textlike_segments(data: bytes, method: str) -> list[Segment]:
    raw = data.decode("utf-8", errors="replace")
    out: list[Segment] = []
    section: str | None = None
    for text, start, end in _paragraphs(raw):
        # Track the nearest preceding Markdown heading so prose cites its section.
        if text.startswith("#"):
            section = text.lstrip("#").strip() or section
        out.append(Segment(text=text, index=len(out), method=method,
                            section=section, char_start=start, char_end=end))
    if not out and raw.strip():
        out.append(Segment(text=raw.strip(), index=0, method=method))
    return out


def _tabular_segments(data: bytes, delimiter: str, table_name: str) -> list[Segment]:
    raw = data.decode("utf-8", errors="replace")
    reader = csv.reader(io.StringIO(raw), delimiter=delimiter)
    out: list[Segment] = []
    header: list[str] = []
    for r, row in enumerate(reader, start=1):
        cells = [str(c).strip() for c in row]
        if not any(cells):
            continue
        if r == 1 and not header:
            header = cells
        line = " | ".join(cells)
        out.append(Segment(text=line, index=len(out), method="csv",
                           sheet=table_name, row=r, cell_range=f"R{r}"))
    return out


def _pdf_segments(data: bytes, enable_ocr: bool = False, filename: str = "") -> list[Segment]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise UnsupportedDocumentType("PDF support requires the 'pypdf' package.") from exc
    reader = PdfReader(io.BytesIO(data))
    out: list[Segment] = []

    fitz_doc = None
    if enable_ocr:
        try:
            import fitz
            fitz_doc = fitz.open(stream=data, filetype="pdf")
        except Exception:
            fitz_doc = None

    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        if len(txt) >= 3:
            # Digital text exists: preserve fast digital extraction with exact page provenance
            out.append(Segment(text=txt, index=len(out), method="pdf_text", page=idx, confidence=1.0, needs_ocr=False))
        else:
            # Scanned or image-only page (< 3 chars)
            if fitz_doc is not None and enable_ocr:
                try:
                    fitz_page = fitz_doc.load_page(idx - 1)
                    pix = fitz_page.get_pixmap(dpi=150)
                    img_bytes = pix.tobytes("png")

                    if pix.width == 0 or pix.height == 0:
                        out.append(Segment(
                            text="[Blank Page]", index=len(out), method="pdf_ocr", page=idx,
                            confidence=1.0, needs_ocr=False
                        ))
                        continue

                    # Invoke OCR via VisionService
                    from apps.llm.vision.service import VisionService
                    ocr_res = VisionService.ocr_page(img_bytes, page_number=idx, filename=filename or f"page_{idx}.png")
                    extracted_text = (ocr_res.get("text") or "").strip()
                    conf = ocr_res.get("confidence")  # Genuine provider confidence or None; never hardcoded!
                    is_blank = bool(ocr_res.get("is_blank", False))

                    if is_blank and not extracted_text:
                        extracted_text = "[Blank Page]"
                        conf = 1.0

                    out.append(Segment(
                        text=extracted_text,
                        index=len(out),
                        method="pdf_ocr",
                        page=idx,
                        section=ocr_res.get("heading") or f"Page {idx}",
                        confidence=conf if conf is not None else (1.0 if extracted_text else 0.0),
                        needs_ocr=False,
                    ))
                except Exception:
                    # OCR unavailable or failed: keep honest needs_ocr flag with 0.0 confidence
                    out.append(Segment(
                        text="", index=len(out), method="pdf_ocr_needed", page=idx,
                        confidence=0.0, needs_ocr=True
                    ))
            else:
                out.append(Segment(
                    text="", index=len(out), method="pdf_ocr_needed", page=idx,
                    confidence=0.0, needs_ocr=True
                ))

    if fitz_doc is not None:
        try:
            fitz_doc.close()
        except Exception:
            pass

    return out


def _docx_segments(data: bytes) -> list[Segment]:
    try:
        import docx  # python-docx
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise UnsupportedDocumentType("DOCX support requires the 'python-docx' package.") from exc
    document = docx.Document(io.BytesIO(data))
    out: list[Segment] = []
    section: str | None = None
    for para in document.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        style = (getattr(para.style, "name", "") or "")
        if style.startswith("Heading") or style == "Title":
            section = text
        out.append(Segment(text=text, index=len(out), method="docx", section=section))
    return out


def _pptx_segments(data: bytes) -> list[Segment]:
    try:
        from pptx import Presentation  # python-pptx
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise UnsupportedDocumentType("PowerPoint support requires the 'python-pptx' package.") from exc
    deck = Presentation(io.BytesIO(data))
    out: list[Segment] = []
    for number, slide in enumerate(deck.slides, start=1):
        lines: list[str] = []
        title: str | None = None
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False):
                t = shape.text_frame.text.strip()
                if t:
                    if title is None:
                        title = t.splitlines()[0][:120]
                    lines.append(t)
            if getattr(shape, "has_table", False):
                for trow in shape.table.rows:
                    cells = [c.text.strip() for c in trow.cells]
                    if any(cells):
                        lines.append(" | ".join(cells))
        notes = getattr(slide, "notes_slide", None)
        note_text = notes.notes_text_frame.text.strip() if notes else ""
        if note_text:
            lines.append(f"[notes] {note_text}")
        body = "\n".join(lines).strip()
        out.append(Segment(text=body, index=len(out), method="pptx",
                           slide=number, section=title,
                           confidence=1.0 if body else 0.5))
    return out


def _xlsx_segments(data: bytes) -> list[Segment]:
    try:
        import openpyxl
        from openpyxl.utils import get_column_letter
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise UnsupportedDocumentType("Excel support requires the 'openpyxl' package.") from exc
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    out: list[Segment] = []
    for sheet_name in wb.sheetnames:
        sheet = wb[sheet_name]
        hidden = getattr(sheet, "sheet_state", "visible") == "hidden"
        name = f"{sheet_name} [Hidden Sheet]" if hidden else sheet_name
        for row in sheet.iter_rows():
            values, cols = [], []
            for cell in row:
                v = cell.value
                if v is None or str(v).strip() == "":
                    values.append("—")
                elif hasattr(v, "strftime"):
                    values.append(v.strftime("%Y-%m-%d"))
                    cols.append(cell.column)
                else:
                    values.append(str(v).strip())
                    cols.append(cell.column)
            if not cols:
                continue
            first = get_column_letter(min(cols))
            last = get_column_letter(max(cols))
            r = row[0].row
            # Trim trailing empty placeholders so the line reads cleanly.
            while values and values[-1] == "—":
                values.pop()
            out.append(Segment(
                text=" | ".join(values), index=len(out), method="xlsx",
                sheet=name, row=r, cell_range=f"{first}{r}:{last}{r}"))
    wb.close()
    return out


def extract_segments(filename: str, data: bytes, mime: str = "", enable_ocr: bool = False) -> Extraction:
    """Read a (non-image) document into located segments. Mirrors extract_text's
    security and unsupported-type behaviour so callers can swap it in safely."""
    validate_file_security(filename, data)
    suffix = Path(filename).suffix.lower()

    if suffix in _TABULAR:
        segs = _tabular_segments(data, _TABULAR[suffix], Path(filename).stem)
        method = "csv"
    elif suffix in _CODE:
        segs = [Segment(text=_code(data).strip(), index=0, method="code")]
        method = "code"
    elif suffix in _MARKUP:
        segs = _textlike_segments(_markup(data).encode("utf-8"), "markup")
        method = "markup"
    elif suffix in _TEXTLIKE:
        segs = _textlike_segments(data, "text")
        method = "text"
    elif suffix == ".pdf":
        segs = _pdf_segments(data, enable_ocr=enable_ocr, filename=filename)
        method = "pdf"
    elif suffix == ".docx":
        segs = _docx_segments(data)
        method = "docx"
    elif suffix == ".pptx":
        segs = _pptx_segments(data)
        method = "pptx"
    elif suffix == ".xlsx":
        segs = _xlsx_segments(data)
        method = "xlsx"
    elif suffix in IMAGE_SUFFIXES:
        raise UnsupportedDocumentType(
            f"{suffix} is an image; read it through the vision path, not the text extractor."
        )
    else:
        raise UnsupportedDocumentType(f"I cannot read {suffix or 'that file type'} as a document.")

    return Extraction(filename=filename, mime=mime or "", method=method, segments=segs)

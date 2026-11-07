"""Render an answer as a PDF a person would be willing to send to someone else.

Markdown in, a clean document out: title, date, headings, bullets, tables, and the same
disclosure the screen shows. Deliberately plain — a founder printing this for a meeting
wants legible, not decorated.
"""
from __future__ import annotations

import io
import re
from datetime import datetime
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    ListFlowable,
    ListItem,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

#: A font that has the rupee sign and the accented Latin we need. ReportLab's built-in
#: Helvetica does not, and a price rendered as a box is worse than no price.
_FONT_CANDIDATES = (
    ("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
     "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
    ("/usr/local/lib/python3.12/site-packages/matplotlib/mpl-data/fonts/ttf/DejaVuSans.ttf",
     "/usr/local/lib/python3.12/site-packages/matplotlib/mpl-data/fonts/ttf/DejaVuSans-Bold.ttf"),
    ("C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/arialbd.ttf"),
    ("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/segoeuib.ttf"),
)

FONT, FONT_BOLD = "Helvetica", "Helvetica-Bold"


def register_fonts() -> tuple[str, str]:
    """Pick the first Unicode font that exists. Cached by ReportLab after the first call."""
    global FONT, FONT_BOLD
    if FONT != "Helvetica":
        return FONT, FONT_BOLD
    for regular, bold in _FONT_CANDIDATES:
        if Path(regular).exists():
            try:
                pdfmetrics.registerFont(TTFont("SalaarSans", regular))
                pdfmetrics.registerFont(
                    TTFont("SalaarSans-Bold", bold if Path(bold).exists() else regular))
                FONT, FONT_BOLD = "SalaarSans", "SalaarSans-Bold"
                return FONT, FONT_BOLD
            except Exception:  # noqa: BLE001 - fall through to the next candidate
                continue
    return FONT, FONT_BOLD


def _styles() -> dict[str, ParagraphStyle]:
    regular, bold = register_fonts()
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle("t", parent=base["Title"], fontName=bold,
                                fontSize=17, leading=22, alignment=TA_LEFT, spaceAfter=2),
        "meta": ParagraphStyle("m", parent=base["Normal"], fontName=regular,
                               fontSize=8.5, leading=12, textColor=colors.HexColor("#6b6b6b"),
                               spaceAfter=14),
        "h": ParagraphStyle("h", parent=base["Heading2"], fontName=bold,
                            fontSize=12, leading=16, spaceBefore=13, spaceAfter=5),
        "body": ParagraphStyle("b", parent=base["Normal"], fontName=regular,
                               fontSize=10, leading=15.5, spaceAfter=7),
        "bullet": ParagraphStyle("bu", parent=base["Normal"], fontName=regular,
                                 fontSize=10, leading=15, spaceAfter=3),
    }


def _inline(text: str) -> str:
    """Markdown emphasis to ReportLab's mini-HTML, escaping everything else."""
    text = (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"(?<![*])\*([^*]+)\*", r"<i>\1</i>", text)
    text = re.sub(r"`([^`]+)`", r"<font face='Courier'>\1</font>", text)
    return text


def _blocks(markdown: str) -> list[tuple[str, object]]:
    """Split the answer into typed blocks: heading, bullets, table, paragraph."""
    out: list[tuple[str, object]] = []
    lines = (markdown or "").split("\n")
    bullets: list[str] = []
    paragraph: list[str] = []

    def flush_bullets():
        if bullets:
            out.append(("bullets", list(bullets)))
            bullets.clear()

    def flush_paragraph():
        if paragraph:
            out.append(("paragraph", " ".join(paragraph)))
            paragraph.clear()

    index = 0
    while index < len(lines):
        line = lines[index].rstrip()
        stripped = line.strip()

        is_fence = bool(re.match(r"^`{1,4}\s*(steps|chart|table|cards|json)?", stripped)) or stripped.startswith("```")
        if is_fence:
            # A visual block or code fence: format structured items into clean headings and bullets
            index += 1
            fence_lines = []
            while index < len(lines) and not lines[index].strip().startswith("`"):
                fence_lines.append(lines[index])
                index += 1
            if index < len(lines):
                index += 1
            raw_fence_body = "\n".join(fence_lines).strip()
            try:
                import json
                data = json.loads(raw_fence_body)
                if isinstance(data, dict):
                    if data.get("title"):
                        flush_paragraph()
                        out.append(("heading", str(data["title"])))
                    if "items" in data and isinstance(data["items"], list):
                        flush_bullets()
                        for it in data["items"]:
                            if isinstance(it, dict):
                                when = it.get("when", "")
                                what = it.get("what", "") or it.get("label", "")
                                detail = it.get("detail", "") or it.get("note", "") or it.get("value", "")
                                line_txt = f"<b>{when}:</b> {what}" if when else f"<b>{what}:</b> {detail}"
                                if detail and when:
                                    line_txt += f" — {detail}"
                                bullets.append(line_txt)
                        flush_bullets()
            except Exception:
                pass
            continue

        # Intercept raw JSON leakage
        if stripped.startswith("{") and stripped.endswith("}") and ("\"items\"" in stripped or "\"columns\"" in stripped):
            try:
                import json
                data = json.loads(stripped)
                if isinstance(data, dict) and "items" in data and isinstance(data["items"], list):
                    if data.get("title"):
                        flush_paragraph()
                        out.append(("heading", str(data["title"])))
                    flush_bullets()
                    for it in data["items"]:
                        if isinstance(it, dict):
                            when = it.get("when", "")
                            what = it.get("what", "") or it.get("label", "")
                            detail = it.get("detail", "") or it.get("note", "") or it.get("value", "")
                            line_txt = f"<b>{when}:</b> {what}" if when else f"<b>{what}:</b> {detail}"
                            if detail and when:
                                line_txt += f" — {detail}"
                            bullets.append(line_txt)
                    flush_bullets()
                    index += 1
                    continue
            except Exception:
                index += 1
                continue

        if not stripped:
            flush_paragraph()
            flush_bullets()
            index += 1
            continue

        # Markdown Table Parsing (| col1 | col2 |)
        if stripped.startswith("|") and stripped.endswith("|") and index + 1 < len(lines):
            next_line = lines[index + 1].strip()
            if re.match(r"^\|(\s*:?-+:?\s*\|)+$", next_line):
                flush_paragraph()
                flush_bullets()

                def _parse_row(row_str: str) -> list[str]:
                    return [c.strip() for c in row_str.strip().split("|")[1:-1]]

                raw_headers = _parse_row(stripped)
                table_rows = []
                j = index + 2
                while j < len(lines) and lines[j].strip().startswith("|") and lines[j].strip().endswith("|"):
                    table_rows.append(_parse_row(lines[j].strip()))
                    j += 1

                styles = _styles()
                header_paras = [Paragraph(f"<b>{_inline(h)}</b>", styles["body"]) for h in raw_headers]
                body_paras = [
                    [Paragraph(_inline(cell), styles["body"]) for cell in row]
                    for row in table_rows
                ]
                table_data = [header_paras] + body_paras
                num_cols = max(len(raw_headers), 1)
                available_width = 170 * mm  # A4 width 210mm - 40mm margins
                col_width = available_width / num_cols

                t = Table(table_data, colWidths=[col_width] * num_cols)
                t.setStyle(TableStyle([
                    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#F8F7F4')),
                    ('TEXTCOLOR', (0, 0), (-1, 0), colors.HexColor('#111111')),
                    ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
                    ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
                    ('TOPPADDING', (0, 0), (-1, -1), 5),
                    ('LINEBELOW', (0, 0), (-1, 0), 1.2, colors.HexColor('#D8D4CC')),
                    ('LINEBELOW', (0, 1), (-1, -1), 0.5, colors.HexColor('#EFECE6')),
                ]))
                out.append(("table", t))
                index = j
                continue

        heading = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if heading:
            flush_paragraph()
            flush_bullets()
            out.append(("heading", heading.group(2)))
            index += 1
            continue

        bullet = re.match(r"^[-*+]\s+(.*)$", stripped)
        if bullet:
            flush_paragraph()
            bullets.append(bullet.group(1))
            index += 1
            continue

        numbered = re.match(r"^\d+[.)]\s+(.*)$", stripped)
        if numbered:
            flush_paragraph()
            bullets.append(numbered.group(1))
            index += 1
            continue

        paragraph.append(stripped)
        index += 1

    flush_paragraph()
    flush_bullets()
    return out


def render(*, title: str, markdown: str, language: str = "en-IN",
           as_of: str | None = None) -> bytes:
    """The PDF, as bytes."""
    styles = _styles()
    regular, _bold = register_fonts()
    buffer = io.BytesIO()

    doc = SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=20 * mm, rightMargin=20 * mm,
        topMargin=18 * mm, bottomMargin=18 * mm,
        title=title or "Salaar", author="Salaar",
    )

    story: list = [Paragraph(_inline(title or "Salaar"), styles["title"])]
    stamp = as_of or datetime.now().strftime("%d %B %Y")
    story.append(Paragraph(
        f"Prepared by Salaar · {stamp} · {language}<br/>"
        f"Estimates and recommendations are labelled in the text. "
        f"Verify anything you will act on.", styles["meta"]))

    for kind, value in _blocks(markdown):
        if kind == "heading":
            story.append(Paragraph(_inline(value), styles["h"]))
        elif kind == "paragraph":
            story.append(Paragraph(_inline(value), styles["body"]))
        elif kind == "bullets":
            story.append(ListFlowable(
                [ListItem(Paragraph(_inline(item), styles["bullet"]), leftIndent=12)
                 for item in value],
                bulletType="bullet", start="•", leftIndent=12, bulletFontName=regular,
                bulletFontSize=9, spaceAfter=8))
        elif kind == "table":
            story.append(value)

    doc.build(story)
    return buffer.getvalue()

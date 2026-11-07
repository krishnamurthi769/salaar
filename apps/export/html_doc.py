"""Markdown → a printable, themed HTML document.

This replaces the ReportLab path for one reason: **ReportLab cannot shape Indic scripts.**
A Telugu plan exported through it came out with broken glyphs, because ReportLab draws
glyphs one at a time and Devanagari and Telugu need a shaping engine. A browser has one.

So the answer is to render the document as HTML and let Chrome print it. That also makes
themes trivial — a theme is CSS variables rather than ReportLab primitives — and gives us
real page-break control, footers and hanging indents for free.
"""
from __future__ import annotations

import html
import re

from apps.export.themes import Theme


def _inline(text: str) -> str:
    """Markdown emphasis to HTML. Everything else is escaped first."""
    text = html.escape(text or "", quote=False)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![*\w])\*([^*\n]+)\*(?![*\w])", r"<em>\1</em>", text)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)",
                  r'<a href="\2">\1</a>', text)
    return text


def _blocks(markdown: str) -> list[tuple[str, object]]:
    """Split into typed blocks. Tables and lists are handled; code fences are dropped."""
    out: list[tuple[str, object]] = []
    lines = (markdown or "").split("\n")
    bullets: list[str] = []
    paragraph: list[str] = []
    table: list[list[str]] = []
    in_fence = False

    def flush():
        nonlocal bullets, paragraph, table
        if paragraph:
            out.append(("p", " ".join(paragraph)))
            paragraph = []
        if bullets:
            out.append(("ul", list(bullets)))
            bullets = []
        if table:
            out.append(("table", list(table)))
            table = []

    index = 0
    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()

        is_fence = bool(re.match(r"^`{1,4}\s*(steps|chart|table|cards|json)?", stripped)) or stripped.startswith("```")
        if is_fence:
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
                        flush()
                        out.append(("h3", str(data["title"])))
                    if "items" in data and isinstance(data["items"], list):
                        flush()
                        for it in data["items"]:
                            if isinstance(it, dict):
                                when = it.get("when", "")
                                what = it.get("what", "") or it.get("label", "")
                                detail = it.get("detail", "") or it.get("note", "") or it.get("value", "")
                                line_txt = f"<b>{when}:</b> {what}" if when else f"<b>{what}:</b> {detail}"
                                if detail and when:
                                    line_txt += f" — {detail}"
                                bullets.append(line_txt)
                        flush()
            except Exception:
                pass
            continue

        # Intercept raw JSON leakage
        if (stripped.startswith("{") or stripped.startswith("`")) and ("\"items\"" in stripped or "\"columns\"" in stripped or "\"series\"" in stripped):
            json_str = stripped.strip("`").strip()
            try:
                import json
                data = json.loads(json_str)
                if isinstance(data, dict) and (data.get("title") or "items" in data):
                    if data.get("title"):
                        flush()
                        out.append(("h3", str(data["title"])))
                    if "items" in data and isinstance(data["items"], list):
                        flush()
                        for it in data["items"]:
                            if isinstance(it, dict):
                                when = it.get("when", "")
                                what = it.get("what", "") or it.get("label", "")
                                detail = it.get("detail", "") or it.get("note", "") or it.get("value", "")
                                line_txt = f"<b>{when}:</b> {what}" if when else f"<b>{what}:</b> {detail}"
                                if detail and when:
                                    line_txt += f" — {detail}"
                                bullets.append(line_txt)
                        flush()
                    index += 1
                    continue
            except Exception:
                pass
            index += 1
            continue

        if stripped.startswith("|"):
            inner = stripped.strip("|")
            if not re.fullmatch(r"[\s:|-]+", inner):
                table.append([cell.strip() for cell in inner.split("|")])
            index += 1
            continue
        if table:
            flush()

        if stripped.startswith(">"):
            if paragraph or bullets or table:
                flush()
            quote_lines = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quote_lines.append(lines[index].strip().lstrip(">").strip())
                index += 1
            out.append(("quote", " ".join(q for q in quote_lines if q)))
            continue

        if not stripped:
            flush()
            index += 1
            continue

        heading = re.match(r"^(#{1,4})\s+(.*)$", stripped)
        if heading:
            flush()
            out.append((f"h{len(heading.group(1))}", heading.group(2)))
            index += 1
            continue

        bullet = re.match(r"^[-*+]\s+(.*)$", stripped)
        numbered = re.match(r"^\d+[.)]\s+(.*)$", stripped)
        if bullet or numbered:
            if paragraph:
                out.append(("p", " ".join(paragraph)))
                paragraph = []
            bullets.append((bullet or numbered).group(1))
            index += 1
            continue

        paragraph.append(stripped)
        index += 1

    flush()
    return out


def _table_html(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    head = rows[0]
    body = rows[1:]
    head_html = "".join(f"<th>{_inline(c)}</th>" for c in head)
    body_html = "".join(
        "<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in row) + "</tr>" for row in body
    )
    return f"<table><thead><tr>{head_html}</tr></thead><tbody>{body_html}</tbody></table>"


def _ornament_svg(kind: str) -> str:
    """The arch, as a watermark. Drawn, not loaded — so the PDF needs no asset files."""
    if kind != "arch":
        return ""
    return (
        '<svg class="ornament" viewBox="0 0 874 1120" fill="none" '
        'stroke="currentColor" stroke-width="9" aria-hidden="true">'
        '<path d="M12 1110 L12 470 Q12 300 200 210 Q330 148 437 12 '
        'Q544 148 674 210 Q862 300 862 470 L862 1110"/></svg>'
    )


CSS = """
@page { size: A4; margin: 18mm 17mm 20mm; }
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body {
  margin: 0; background: var(--paper); color: var(--ink);
  font-family: var(--body); font-size: var(--size); line-height: var(--leading);
  font-feature-settings: "kern" 1; text-rendering: optimizeLegibility;
}
.page { position: relative; }

/* A quoted block carries the verdict or the caveat — set it apart without shouting. */
blockquote {
  margin: 10pt 0; padding: 9pt 13pt; border-left: 2.5pt solid var(--accent);
  background: color-mix(in srgb, var(--accent) 6%, transparent);
  font-size: calc(var(--size) * 1.02); color: var(--ink);
}

/* ---------- header ---------- */
.head { border-bottom: 1.2pt solid var(--accent); padding-bottom: 10pt; margin-bottom: 16pt; }
.head .mark { display: flex; align-items: baseline; gap: 8pt; }
.head .dot {
  width: 9pt; height: 9pt; border-radius: 50%; background: var(--accent);
  display: inline-block;
}
.head .brand { font-family: var(--head); font-size: 9pt; letter-spacing: .18em;
  text-transform: uppercase; color: var(--accent); font-weight: 600; }
.title { font-family: var(--head); font-weight: 600; font-size: 25pt; line-height: 1.12;
  letter-spacing: -.022em; margin: 10pt 0 0; color: var(--ink); }
.meta { font-family: var(--mono); font-size: 7.6pt; letter-spacing: .09em;
  text-transform: uppercase; color: var(--ink-soft); margin-top: 7pt; opacity: .85; }

/* ---------- body ---------- */
h1, h2, h3, h4 { font-family: var(--head); font-weight: 600; letter-spacing: -.012em;
  color: var(--ink); page-break-after: avoid; break-after: avoid; }
h1 { font-size: 17pt; margin: 22pt 0 7pt; }
h2 { font-size: 13.5pt; margin: 19pt 0 6pt; }
h3 { font-size: 11.5pt; margin: 15pt 0 5pt; }
h4 { font-size: 10pt; margin: 12pt 0 4pt; text-transform: uppercase; letter-spacing: .06em;
  color: var(--accent); }

/* the heading treatments a theme can choose */
.h-rule h2, .h-rule h3 { border-bottom: .6pt solid var(--rule); padding-bottom: 3pt; }
.h-caps h2 { text-transform: uppercase; letter-spacing: .07em; font-size: 10.5pt;
  color: var(--accent); }
.h-bar h2 { border-left: 3pt solid var(--accent); padding-left: 8pt; }
.h-plain h2 { font-weight: 600; }

p { margin: 0 0 8pt; }
p + p { margin-top: 0; }
strong { font-weight: 600; color: var(--ink); }
em { font-style: italic; }
code { font-family: var(--mono); font-size: .88em; background: rgba(0,0,0,.045);
  padding: .1em .35em; border-radius: 2pt; }
a { color: var(--accent); text-decoration: none; border-bottom: .5pt solid currentColor; }

ul { margin: 0 0 9pt; padding-left: 15pt; }
li { margin-bottom: 3.5pt; }
li::marker { color: var(--accent); }

table { width: 100%; border-collapse: collapse; margin: 9pt 0 12pt; font-size: .93em;
  page-break-inside: avoid; break-inside: avoid; }
th { text-align: left; font-family: var(--mono); font-size: .74em; letter-spacing: .09em;
  text-transform: uppercase; color: var(--ink-soft); font-weight: 500;
  border-bottom: 1pt solid var(--accent); padding: 0 7pt 5pt; }
td { padding: 5pt 7pt; border-bottom: .5pt solid var(--rule); vertical-align: top; }
tbody tr:last-child td { border-bottom: none; }

/* ---------- the arch ---------- */
.ornament {
  /* A watermark, not a picture. It sits low so the crown of the arch shows and the
     rest runs off the page, and it is faint enough to read through. */
  position: fixed; left: 50%; transform: translateX(-50%); bottom: -58mm;
  width: 104mm; height: 133mm; color: var(--accent); opacity: .038;
  pointer-events: none; z-index: 0;
}
.content { position: relative; z-index: 1; }

/* ---------- footer ---------- */
.foot {
  position: fixed; left: 0; right: 0; bottom: 8mm;
  font-family: var(--mono); font-size: 6.8pt; letter-spacing: .1em;
  text-transform: uppercase; color: var(--ink-soft); opacity: .6;
  display: flex; justify-content: space-between;
  border-top: .5pt solid var(--rule); padding-top: 4pt;
}

/* density */
.d-airy p { margin-bottom: 10pt; }
.d-airy li { margin-bottom: 5pt; }
.d-compact p { margin-bottom: 6pt; }
.d-compact h2 { margin-top: 14pt; }
.d-compact li { margin-bottom: 2pt; }

/* alignment */
.a-center .title, .a-center .head, .a-center .meta { text-align: center; }
.a-center .head .mark { justify-content: center; }
.a-center h1, .a-center h2, .a-center h3 { text-align: center; }

/* first heading after the title should not push a gap */
.content > h1:first-child, .content > h2:first-child { margin-top: 6pt; }
"""


def render(*, title: str, markdown: str, theme: Theme, language: str = "en-IN",
           as_of: str = "", subject: str = "") -> str:
    """The complete HTML document, ready for Chrome to print."""
    blocks = _blocks(markdown)

    # The title is already printed in the header. If the answer opens with the same line as
    # a heading — which it usually does — drop it rather than print it twice on one page.
    if blocks and blocks[0][0] in {"h1", "h2"}:
        first = re.sub(r"[^a-z0-9]+", "", str(blocks[0][1]).lower())
        if first and first == re.sub(r"[^a-z0-9]+", "", (title or "").lower()):
            blocks = blocks[1:]

    body_parts: list[str] = []
    for kind, value in blocks:
        if kind == "p":
            body_parts.append(f"<p>{_inline(value)}</p>")
        elif kind == "ul":
            items = "".join(f"<li>{_inline(item)}</li>" for item in value)
            body_parts.append(f"<ul>{items}</ul>")
        elif kind == "table":
            body_parts.append(_table_html(value))
        elif kind == "quote":
            body_parts.append(f'<blockquote>{_inline(value)}</blockquote>')
        elif kind.startswith("h"):
            level = kind[1]
            body_parts.append(f"<h{level}>{_inline(value)}</h{level}>")

    heading_class = {
        "rule": "h-rule", "caps": "h-caps", "bar": "h-bar", "plain": "h-plain",
    }.get(theme.heading_style, "h-rule")

    brand = theme.letterhead or "Salaar · Starto India"
    meta_bits = [b for b in (as_of, language, subject) if b]
    meta = " · ".join(meta_bits)

    foot_left = html.escape(theme.footer) if theme.footer else ""
    foot_right = html.escape(brand)

    return f"""<!DOCTYPE html>
<html lang="{html.escape(language.split('-')[0] or 'en')}">
<head>
<meta charset="utf-8">
<title>{html.escape(title)}</title>
<style>
:root {{
  --accent: {theme.accent};
  --ink: {theme.ink};
  --ink-soft: {theme.ink_soft};
  --paper: {theme.paper};
  --rule: {theme.rule};
  --head: {theme.head_font};
  --body: {theme.body_font};
  --mono: {theme.mono_font};
  --size: {theme.size}pt;
  --leading: {theme.leading};
}}
{CSS}
</style>
</head>
<body class="d-{theme.density} a-{theme.align} {heading_class}">
{_ornament_svg(theme.ornament)}
<div class="page">
  <div class="head">
    <div class="mark"><span class="dot"></span><span class="brand">{html.escape(brand)}</span></div>
    <div class="title">{html.escape(title)}</div>
    {f'<div class="meta">{html.escape(meta)}</div>' if meta else ''}
  </div>
  <div class="content">
    {''.join(body_parts)}
  </div>
</div>
<div class="foot"><span>{foot_left}</span><span>{foot_right}</span></div>
</body>
</html>"""

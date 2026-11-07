# Document themes

A plan used to leave SALAAR in one layout, looking identical to everyone else's. A person
taking a plan to a bank in Warangal and a founder taking one to an investor in Bengaluru
are not sending the same document.

## The five looks

| Theme | For | What it changes |
|---|---|---|
| **Arch** | anyone, any question | Warm paper `#FBF8F2`, terracotta, serif heads, the arch as a watermark |
| **Bazaar** | a stall, a shop, a coaching centre | 12pt type, airier leading, terracotta bars on headings — meant to be printed and read on paper |
| **Ledger** | costs, unit economics, comparisons | 9.6pt, compact, teal accent, uppercase headings, no ornament |
| **Boardroom** | investors, banks, board packs | White, black accent, spacious, no ornament |
| **Letterhead** | a bank, a supplier | The founder's own business name at the top, plain below |

A theme is a **dataclass, not code** (`apps/export/themes.py`). Adding one means adding a
dictionary. `GET /v1/export/themes` publishes the list, so the picker needs no frontend
change when a theme is added.

## Why the renderer moved to Chrome

ReportLab draws glyph by glyph, and **Devanagari and Telugu need a shaping engine**. A
Telugu plan exported through it came out with broken conjuncts — a document the founder
could not send to anyone, with no indication why.

Chrome has a shaping engine. So the document is rendered as HTML and printed with
`chrome --headless --print-to-pdf`. That also makes themes CSS variables instead of
ReportLab primitives, and gives real page-break control and fixed footers for free.

**No new Python dependency.** Chrome's own CLI is enough.

### Fonts

Every stack names an Indic face explicitly before falling back:

```
"Fraunces", "Noto Serif", "Noto Serif Devanagari", "Noto Serif Telugu",
"Noto Serif Tamil", "Noto Serif Kannada", Georgia, serif
```

Without that, Chrome picks a Latin font and shapes Indic text badly. This is the single
most important line in the file.

### The fallback

`apps/export/chromium.py` searches for a browser in the usual places on Linux, macOS and
Windows. If it finds none, `BrowserUnavailable` is raised and the endpoint falls back to
ReportLab — a Latin-only PDF rather than a failed export. The response says which renderer
ran in `X-Salaar-Renderer`, so a support question can be answered.

Override the location with `SALAAR_CHROME=/path/to/chrome`.

## Letterhead

```python
theme = replace(get("letterhead"), letterhead="Sri Lakshmi Tea Stall")
```

The founder's own name replaces the Salaar mark at the top of the page.

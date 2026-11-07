"""Document themes, and printing through Chrome.

Two things are being protected here.

**Indic scripts must survive export.** ReportLab drew glyph by glyph and turned a Telugu
plan into broken shapes; a browser has a shaping engine. If this regresses, every
non-English founder silently gets a document they cannot send to anyone.

**A theme must be data.** Adding a look should mean adding a dictionary, not editing the
renderer — and a bad theme id must never fail an export.
"""
from __future__ import annotations

import pytest

from apps.export import chromium
from apps.export.html_doc import render as render_html
from apps.export.themes import DEFAULT_THEME, THEMES, catalogue, get

pytestmark = pytest.mark.django_db

TELUGU = (
    "# వరంగల్‌లో టీ షాప్\n\n"
    "మీకు ₹2 లక్షలు ఉన్నాయి. ఇది పని చేస్తుంది.\n\n"
    "## ఖర్చులు\n\n"
    "- **అద్దె** — నెలకు ₹8,000\n"
    "- **సిబ్బంది** — నెలకు ₹12,000\n"
)

ENGLISH = (
    "# Tea stall in Warangal\n\n"
    "You have ₹2 lakh.\n\n"
    "## What it costs\n\n- **Rent** — ₹8,000\n- **Staff** — ₹12,000\n\n"
    "| Item | Amount |\n| --- | --- |\n| Cups per day | 120 |\n"
)


# ---------------------------------------------------------------- the catalogue
class TestThemes:
    def test_there_are_themes_for_different_readers(self):
        ids = set(THEMES)
        assert {"arch", "bazaar", "ledger", "boardroom", "letterhead"} <= ids

    def test_every_theme_declares_what_the_renderer_needs(self):
        for theme in THEMES.values():
            assert theme.head_font and theme.body_font and theme.mono_font
            assert theme.accent.startswith("#") and len(theme.accent) == 7
            assert theme.density in {"airy", "regular", "compact"}
            assert theme.heading_style in {"plain", "rule", "caps", "bar"}
            assert theme.ornament in {"arch", "peacock", "none"}

    def test_every_font_stack_names_an_indic_face(self):
        """Chrome falls back to a Latin font otherwise, and shapes Devanagari badly."""
        for theme in THEMES.values():
            for stack in (theme.head_font, theme.body_font):
                assert "Noto" in stack or "Nirmala" in stack, (
                    f"{theme.id} has no Indic face in its stack: {stack}"
                )

    def test_an_unknown_theme_falls_back_rather_than_failing(self):
        assert get("does-not-exist").id == DEFAULT_THEME
        assert get(None).id == DEFAULT_THEME
        assert get("").id == DEFAULT_THEME

    def test_the_catalogue_is_what_a_picker_needs(self):
        for entry in catalogue():
            assert set(entry) == {"id", "name", "blurb", "accent", "ornament", "density"}


# ---------------------------------------------------------------- the HTML
class TestTheDocument:
    def test_the_theme_reaches_the_css(self):
        html = render_html(title="T", markdown=ENGLISH, theme=get("ledger"))
        assert "--accent: #0D6D6A" in html
        assert "h-caps" in html          # ledger sets caps headings
        assert "d-compact" in html

    def test_the_arch_is_drawn_not_loaded(self):
        """The PDF must not depend on an asset file being present at print time."""
        html = render_html(title="T", markdown=ENGLISH, theme=get("arch"))
        assert "<svg" in html and "ornament" in html
        assert "<img" not in html

    def test_a_plain_theme_has_no_ornament(self):
        html = render_html(title="T", markdown=ENGLISH, theme=get("boardroom"))
        assert 'class="ornament"' not in html

    def test_the_title_is_not_printed_twice(self):
        """An answer almost always opens with its own title as a heading."""
        html = render_html(title="Tea stall in Warangal", markdown=ENGLISH,
                           theme=get("arch"))
        body = html.split('<div class="content">', 1)[1]
        assert "<h1>Tea stall in Warangal</h1>" not in body

    def test_markdown_becomes_real_structure(self):
        html = render_html(title="T", markdown=ENGLISH, theme=get("arch"))
        assert "<h2>What it costs</h2>" in html
        assert "<ul>" in html and "<li>" in html
        assert "<table>" in html and "<th>Item</th>" in html

    def test_a_table_is_not_split_across_a_page(self):
        """A break in the middle of a unit-economics table makes it unreadable."""
        html = render_html(title="T", markdown=ENGLISH, theme=get("arch"))
        assert "page-break-inside: avoid" in html

    def test_html_in_the_answer_is_escaped(self):
        """The answer can contain anything, including a script tag."""
        html = render_html(
            title="T",
            markdown='<script>alert(1)</script> and <img src=x onerror=alert(1)>',
            theme=get("arch"),
        )
        # Everything the answer contains is escaped, so a tag can only ever appear as
        # literal text — there is no live element for a browser to act on.
        body = html.split('<div class="content">', 1)[1]
        assert "<script>" not in body
        assert "<img" not in body
        assert "&lt;script&gt;" in body, "the text should still be visible, just inert"

    def test_a_letterhead_replaces_the_house_mark(self):
        from dataclasses import replace

        theme = replace(get("letterhead"), letterhead="Sri Lakshmi Tea Stall")
        html = render_html(title="T", markdown=ENGLISH, theme=theme)
        assert "Sri Lakshmi Tea Stall" in html
        assert "SALAAR · STARTO INDIA" not in html.upper()


# ---------------------------------------------------------------- the print
@pytest.mark.skipif(not chromium.available(), reason="no Chrome on this machine")
class TestPrinting:
    def test_it_produces_a_real_pdf(self):
        html = render_html(title="T", markdown=ENGLISH, theme=get("arch"))
        pdf = chromium.render(html)
        assert pdf[:4] == b"%PDF"
        assert len(pdf) > 5000

    def test_telugu_survives_the_print(self):
        """The whole reason for moving off ReportLab. If this fails, a Telugu founder gets
        a document full of broken shapes and no way to know why."""
        import pymupdf

        html = render_html(title="వరంగల్ టీ షాప్", markdown=TELUGU,
                           theme=get("arch"), language="te-IN")
        pdf = chromium.render(html)
        document = pymupdf.open(stream=pdf, filetype="pdf")
        text = document[0].get_text()

        # The font must be a Telugu-capable face, not a Latin one substituting tofu.
        fonts = {f[3] for f in document[0].get_fonts()}
        assert any("Telugu" in name or "Noto" in name or "Nirmala" in name for name in fonts), (
            f"no Indic font in the PDF; got {fonts}"
        )
        # And the words must come back, not boxes.
        assert "వరంగల్" in text or "టీ" in text, f"Telugu text did not survive: {text[:120]!r}"

    def test_a_missing_browser_is_a_typed_error_the_caller_can_catch(self, monkeypatch):
        """The endpoint falls back to ReportLab on this. It must not be a bare Exception."""
        monkeypatch.setattr(chromium, "find_chrome", lambda: None)
        with pytest.raises(chromium.BrowserUnavailable):
            chromium.render("<html></html>")


# ---------------------------------------------------------------- the endpoint
class TestTheEndpoint:
    def test_the_theme_list_is_public(self, client):
        response = client.get("/v1/export/themes")
        assert response.status_code == 200
        body = response.json()
        assert body["default"] == "arch"
        assert len(body["themes"]) >= 5

    def test_an_export_names_the_theme_it_used(self, auth_client):
        response = auth_client.post(
            "/v1/export/pdf",
            {"markdown": ENGLISH, "title": "Plan", "theme": "ledger"},
            format="json",
        )
        assert response.status_code == 200
        assert response.content[:4] == b"%PDF"
        assert response["X-Salaar-Theme"] == "ledger"

    def test_a_bad_theme_still_exports(self, auth_client):
        """A theme id is a preference, not a precondition."""
        response = auth_client.post(
            "/v1/export/pdf",
            {"markdown": ENGLISH, "title": "Plan", "theme": "nonsense"},
            format="json",
        )
        assert response.status_code == 200
        assert response["X-Salaar-Theme"] == "arch"

    def test_the_renderer_is_reported(self, auth_client):
        response = auth_client.post(
            "/v1/export/pdf", {"markdown": ENGLISH, "title": "Plan"}, format="json")
        assert response["X-Salaar-Renderer"] in {"chromium", "reportlab"}


class TestThePickerDoesNotCollide:
    """The document-theme key must not share a name with the light/dark toggle.

    `salaar.theme` already held "light" for the UI theme. The document picker read that
    value, found no such document theme, and rendered as an empty dropdown — the control
    was there and looked broken.
    """

    def test_the_two_keys_are_different(self):
        import pathlib
        import re

        chat_js = pathlib.Path("frontend/assets/chat.js").read_text()
        ui_js = pathlib.Path("frontend/assets/ui.js").read_text()

        def key_of(source: str, const: str) -> str:
            found = re.search(rf'const {const} = "([^"]+)"', source)
            return found.group(1) if found else ""

        document_key = key_of(chat_js, "DOC_THEME_KEY")
        ui_key = key_of(ui_js, "THEME_KEY")
        assert document_key, "the document picker has no storage key"
        assert ui_key, "the ui toggle has no storage key"
        assert document_key != ui_key, (
            f"both use '{document_key}' — the document picker will read the light/dark value"
        )

    def test_an_unknown_stored_value_falls_back(self):
        """A stale key from an older build must not leave the select unselected."""
        import pathlib

        chat_js = pathlib.Path("frontend/assets/chat.js").read_text()
        assert "list.some((t) => t.id === wanted)" in chat_js, (
            "the picker must verify the stored id is a real theme before selecting it"
        )

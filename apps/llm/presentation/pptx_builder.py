"""PowerPoint Presentation Builder using python-pptx."""
from __future__ import annotations

import logging
import os
import uuid
from typing import Optional

from django.conf import settings
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

from apps.llm.presentation.theme import PresentationTheme, get_theme
from apps.llm.presentation.types import PresentationArtifact, PresentationOutline, SlideContent

logger = logging.getLogger("salaar.presentation.builder")


class PowerPointBuilder:
    """Builds valid, styled 16:9 widescreen PowerPoint presentations."""

    def __init__(self, theme_name: str = "salaar") -> None:
        self.theme: PresentationTheme = get_theme(theme_name)

    def build(
        self,
        outline: PresentationOutline,
        *,
        conversation_id: Optional[str] = None,
        owner_id: Optional[str] = None,
    ) -> PresentationArtifact:
        prs = Presentation()
        # Set 16:9 widescreen dimensions
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        blank_layout = prs.slide_layouts[6]  # blank slide

        for slide_idx, slide_data in enumerate(outline.slides):
            slide = prs.slides.add_slide(blank_layout)
            self._apply_background(slide)

            if slide_data.slide_type == "title":
                self._render_title_slide(slide, slide_data, outline)
            elif slide_data.slide_type == "metrics":
                self._render_metrics_slide(slide, slide_data)
            elif slide_data.slide_type == "chart" and slide_data.chart_data:
                self._render_chart_slide(slide, slide_data)
            elif slide_data.slide_type == "closing":
                self._render_closing_slide(slide, slide_data)
            else:
                self._render_content_slide(slide, slide_data)

            # Footer on non-title slides
            if slide_data.slide_type != "title":
                self._render_footer(slide, slide_idx + 1, len(outline.slides))

        # Save to media storage
        pres_id = str(uuid.uuid4())
        media_root = getattr(settings, "MEDIA_ROOT", "media")
        rel_dir = os.path.join("presentations", pres_id[:8])
        abs_dir = os.path.join(media_root, rel_dir)
        os.makedirs(abs_dir, exist_ok=True)

        safe_title = "".join(c for c in outline.title if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_")
        filename = f"{safe_title or 'presentation'}_{pres_id[:6]}.pptx"
        abs_path = os.path.join(abs_dir, filename)

        prs.save(abs_path)
        file_size = os.path.getsize(abs_path)

        url_prefix = getattr(settings, "MEDIA_URL", "/media/").rstrip("/")
        download_url = f"{url_prefix}/{rel_dir.replace('\\', '/')}/{filename}"

        titles = [s.title for s in outline.slides]

        return PresentationArtifact(
            id=pres_id,
            title=outline.title,
            filename=filename,
            file_path=abs_path,
            download_url=download_url,
            slide_count=len(outline.slides),
            deck_type=outline.deck_type,
            theme=self.theme.name,
            outline=titles,
            file_size_bytes=file_size,
            is_valid=True,
            conversation_id=conversation_id,
            owner_id=owner_id,
        )

    def _apply_background(self, slide) -> None:
        bg = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(7.5)
        )
        bg.fill.solid()
        bg.fill.fore_color.rgb = self.theme.bg_color
        bg.line.fill.background()

    def _render_title_slide(self, slide, content: SlideContent, outline: PresentationOutline) -> None:
        # Category badge
        badge = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE, Inches(1.2), Inches(1.8), Inches(3.2), Inches(0.45)
        )
        badge.fill.solid()
        badge.fill.fore_color.rgb = self.theme.badge_bg
        badge.line.fill.background()
        tf_b = badge.text_frame
        p_b = tf_b.paragraphs[0]
        p_b.text = f"SALAAR STRATEGY • {outline.deck_type.upper().replace('_', ' ')}"
        p_b.font.name = self.theme.font_body
        p_b.font.size = Pt(11)
        p_b.font.bold = True
        p_b.font.color.rgb = self.theme.badge_text

        # Main Title Box
        title_box = slide.shapes.add_textbox(Inches(1.2), Inches(2.5), Inches(10.8), Inches(2.2))
        tf = title_box.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = content.title or outline.title
        p.font.name = self.theme.font_heading
        p.font.size = Pt(40)
        p.font.bold = True
        p.font.color.rgb = self.theme.text_primary

        # Terracotta divider bar
        bar = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE, Inches(1.2), Inches(4.8), Inches(1.5), Inches(0.06)
        )
        bar.fill.solid()
        bar.fill.fore_color.rgb = self.theme.primary_accent
        bar.line.fill.background()

        # Subtitle
        sub_box = slide.shapes.add_textbox(Inches(1.2), Inches(5.1), Inches(10.8), Inches(1.2))
        tf_s = sub_box.text_frame
        tf_s.word_wrap = True
        p_s = tf_s.paragraphs[0]
        p_s.text = content.subtitle or outline.subtitle or f"Target Audience: {outline.audience}"
        p_s.font.name = self.theme.font_body
        p_s.font.size = Pt(18)
        p_s.font.color.rgb = self.theme.text_muted

    def _render_content_slide(self, slide, content: SlideContent) -> None:
        self._render_header(slide, content.title, content.subtitle)

        # Main Content Card
        card = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE, Inches(1.0), Inches(1.8), Inches(11.333), Inches(4.2)
        )
        card.fill.solid()
        card.fill.fore_color.rgb = self.theme.card_bg
        card.line.color.rgb = self.theme.card_border
        card.line.width = Pt(1)

        # Text Frame inside card
        tb = slide.shapes.add_textbox(Inches(1.4), Inches(2.1), Inches(10.5), Inches(3.6))
        tf = tb.text_frame
        tf.word_wrap = True

        for idx, bullet in enumerate(content.bullets):
            p = tf.add_paragraph() if idx > 0 else tf.paragraphs[0]
            p.text = f"•  {bullet}"
            p.font.name = self.theme.font_body
            p.font.size = Pt(17)
            p.font.color.rgb = self.theme.text_primary
            p.space_after = Pt(14)

        # Key Takeaway Box
        if content.key_takeaway:
            takeaway = slide.shapes.add_shape(
                MSO_SHAPE.ROUNDED_RECTANGLE, Inches(1.0), Inches(6.15), Inches(11.333), Inches(0.7)
            )
            takeaway.fill.solid()
            takeaway.fill.fore_color.rgb = self.theme.badge_bg
            takeaway.line.color.rgb = self.theme.primary_accent
            takeaway.line.width = Pt(1)
            tf_t = takeaway.text_frame
            p_t = tf_t.paragraphs[0]
            p_t.text = f"💡 Key Strategic Takeaway: {content.key_takeaway}"
            p_t.font.name = self.theme.font_body
            p_t.font.size = Pt(13)
            p_t.font.bold = True
            p_t.font.color.rgb = self.theme.badge_text

    def _render_metrics_slide(self, slide, content: SlideContent) -> None:
        self._render_header(slide, content.title, content.subtitle or "Key Performance Indicators & Unit Economics")

        metrics = content.metrics or []
        count = min(4, max(1, len(metrics)))
        total_w = 11.333
        gap = 0.3
        card_w = (total_w - (gap * (count - 1))) / count

        left = 1.0
        for m in metrics[:4]:
            card = slide.shapes.add_shape(
                MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(2.0), Inches(card_w), Inches(3.8)
            )
            card.fill.solid()
            card.fill.fore_color.rgb = self.theme.card_bg
            card.line.color.rgb = self.theme.card_border
            card.line.width = Pt(1.5)

            tb = slide.shapes.add_textbox(Inches(left + 0.2), Inches(2.3), Inches(card_w - 0.4), Inches(3.2))
            tf = tb.text_frame
            tf.word_wrap = True

            p_val = tf.paragraphs[0]
            p_val.text = m.get("value", "")
            p_val.font.name = self.theme.font_heading
            p_val.font.size = Pt(32)
            p_val.font.bold = True
            p_val.font.color.rgb = self.theme.primary_accent
            p_val.space_after = Pt(10)

            p_lbl = tf.add_paragraph()
            p_lbl.text = m.get("label", "")
            p_lbl.font.name = self.theme.font_body
            p_lbl.font.size = Pt(15)
            p_lbl.font.bold = True
            p_lbl.font.color.rgb = self.theme.text_primary
            p_lbl.space_after = Pt(8)

            if m.get("delta"):
                p_d = tf.add_paragraph()
                p_d.text = f"Delta: {m['delta']}"
                p_d.font.name = self.theme.font_body
                p_d.font.size = Pt(13)
                p_d.font.color.rgb = self.theme.text_muted

            left += card_w + gap

    def _render_chart_slide(self, slide, content: SlideContent) -> None:
        self._render_header(slide, content.title, content.subtitle)

        # Add native PowerPoint Chart
        chart_info = content.chart_data or {}
        categories = chart_info.get("categories", ["Q1", "Q2", "Q3", "Q4"])
        series_list = chart_info.get("series", [{"name": "Revenue", "values": (10, 20, 30, 40)}])

        chart_data = CategoryChartData()
        chart_data.categories = categories
        for s in series_list:
            chart_data.add_series(s["name"], s["values"])

        x, y, cx, cy = Inches(1.0), Inches(1.8), Inches(7.5), Inches(4.5)
        chart = slide.shapes.add_chart(
            XL_CHART_TYPE.COLUMN_CLUSTERED, x, y, cx, cy, chart_data
        ).chart

        # Side narrative card
        narrative_card = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE, Inches(8.8), Inches(1.8), Inches(3.5), Inches(4.5)
        )
        narrative_card.fill.solid()
        narrative_card.fill.fore_color.rgb = self.theme.card_bg
        narrative_card.line.color.rgb = self.theme.card_border

        tb = slide.shapes.add_textbox(Inches(9.0), Inches(2.1), Inches(3.1), Inches(3.9))
        tf = tb.text_frame
        tf.word_wrap = True

        p_h = tf.paragraphs[0]
        p_h.text = "Data Observations"
        p_h.font.name = self.theme.font_heading
        p_h.font.size = Pt(16)
        p_h.font.bold = True
        p_h.font.color.rgb = self.theme.text_primary
        p_h.space_after = Pt(10)

        for b in content.bullets[:4]:
            p = tf.add_paragraph()
            p.text = f"• {b}"
            p.font.name = self.theme.font_body
            p.font.size = Pt(13)
            p.font.color.rgb = self.theme.text_muted
            p.space_after = Pt(8)

    def _render_closing_slide(self, slide, content: SlideContent) -> None:
        self._render_header(slide, content.title or "Next Steps & Action Plan", "Execution roadmap by SALAAR")

        card = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE, Inches(1.5), Inches(2.0), Inches(10.333), Inches(4.2)
        )
        card.fill.solid()
        card.fill.fore_color.rgb = self.theme.card_bg
        card.line.color.rgb = self.theme.primary_accent
        card.line.width = Pt(2)

        tb = slide.shapes.add_textbox(Inches(2.0), Inches(2.4), Inches(9.333), Inches(3.4))
        tf = tb.text_frame
        tf.word_wrap = True

        p_h = tf.paragraphs[0]
        p_h.text = "Immediate Founder Directives"
        p_h.font.name = self.theme.font_heading
        p_h.font.size = Pt(22)
        p_h.font.bold = True
        p_h.font.color.rgb = self.theme.primary_accent
        p_h.space_after = Pt(16)

        for b in content.bullets:
            p = tf.add_paragraph()
            p.text = f"✓  {b}"
            p.font.name = self.theme.font_body
            p.font.size = Pt(16)
            p.font.color.rgb = self.theme.text_primary
            p.space_after = Pt(12)

    def _render_header(self, slide, title: str, subtitle: Optional[str] = None) -> None:
        title_box = slide.shapes.add_textbox(Inches(1.0), Inches(0.6), Inches(11.333), Inches(1.0))
        tf = title_box.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.text = title
        p.font.name = self.theme.font_heading
        p.font.size = Pt(26)
        p.font.bold = True
        p.font.color.rgb = self.theme.text_primary

        if subtitle:
            p_s = tf.add_paragraph()
            p_s.text = subtitle
            p_s.font.name = self.theme.font_body
            p_s.font.size = Pt(13)
            p_s.font.color.rgb = self.theme.text_muted

    def _render_footer(self, slide, slide_num: int, total_slides: int) -> None:
        footer_box = slide.shapes.add_textbox(Inches(1.0), Inches(6.9), Inches(11.333), Inches(0.4))
        tf = footer_box.text_frame
        p = tf.paragraphs[0]
        p.text = f"SALAAR by Starto India  |  Slide {slide_num} of {total_slides}"
        p.font.name = self.theme.font_body
        p.font.size = Pt(10)
        p.font.color.rgb = self.theme.text_muted

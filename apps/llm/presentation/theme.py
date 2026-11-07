"""Theme and Styling System for PowerPoint Generation."""
from __future__ import annotations

from dataclasses import dataclass
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt


@dataclass(frozen=True)
class PresentationTheme:
    name: str
    bg_color: RGBColor
    card_bg: RGBColor
    card_border: RGBColor
    primary_accent: RGBColor
    text_primary: RGBColor
    text_muted: RGBColor
    badge_bg: RGBColor
    badge_text: RGBColor
    font_heading: str
    font_body: str


# SALAAR Brand Theme: Warm Cream, Terracotta Accent, Dark Ink Typography
THEME_SALAAR = PresentationTheme(
    name="salaar",
    bg_color=RGBColor(255, 253, 248),      # #FFFDF8 warm cream
    card_bg=RGBColor(255, 255, 255),       # #FFFFFF crisp card
    card_border=RGBColor(230, 223, 212),   # #E6DFD4 warm grey border
    primary_accent=RGBColor(200, 90, 50),   # #C85A32 terracotta
    text_primary=RGBColor(17, 17, 17),     # #111111 dark ink
    text_muted=RGBColor(90, 85, 80),       # #5A5550 muted neutral
    badge_bg=RGBColor(246, 238, 226),      # #F6EEE2 light terracotta tint
    badge_text=RGBColor(160, 65, 30),      # #A0411E dark terracotta
    font_heading="Georgia",
    font_body="Calibri",
)

THEME_DARK = PresentationTheme(
    name="minimal_dark",
    bg_color=RGBColor(18, 18, 18),
    card_bg=RGBColor(28, 28, 28),
    card_border=RGBColor(48, 48, 48),
    primary_accent=RGBColor(220, 110, 65),
    text_primary=RGBColor(245, 245, 245),
    text_muted=RGBColor(160, 160, 160),
    badge_bg=RGBColor(40, 30, 25),
    badge_text=RGBColor(230, 130, 80),
    font_heading="Georgia",
    font_body="Calibri",
)

THEMES = {
    "salaar": THEME_SALAAR,
    "minimal_dark": THEME_DARK,
}


def get_theme(name: str = "salaar") -> PresentationTheme:
    return THEMES.get(name.lower(), THEME_SALAAR)

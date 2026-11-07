"""Document themes, as data.

A founder's 90-day plan used to come out of SALAAR in exactly one layout, looking identical
to everyone else's. A person taking a plan to a bank in Warangal and a founder taking one to
an investor in Bengaluru are not sending the same document, and it should not look as if
they are.

A theme is a **dictionary of choices**, not code: fonts, accent colour, density, whether the
arch appears, how headings are set. The renderer reads the dict; adding a theme means adding
data, and a founder can one day write their own.

The fonts matter more than they look. A Telugu or Devanagari plan rendered in a Latin font
falls back to whatever the system has and comes out with broken or mismatched glyphs. Every
stack here names an Indic face explicitly.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Theme:
    """One look. Everything the renderer needs, and nothing it does not."""

    id: str
    name: str
    #: Who it is for, in one line. Shown under the name in the picker.
    blurb: str

    # -- colour -------------------------------------------------------
    accent: str = "#C34B27"       # our terracotta
    ink: str = "#191310"
    ink_soft: str = "#4E453E"
    paper: str = "#FFFFFF"
    rule: str = "#E6DDD4"

    # -- type ---------------------------------------------------------
    head_font: str = ""
    body_font: str = ""
    mono_font: str = ""
    #: base size in pt, and line-height multiplier
    size: float = 10.5
    leading: float = 1.62

    # -- layout -------------------------------------------------------
    #: "single" is one column; "sidebar" puts the meta block to one side.
    layout: str = "single"
    align: str = "left"           # left | center
    heading_style: str = "rule"   # plain | rule | caps | bar
    density: str = "regular"      # airy | regular | compact

    # -- our own marks ------------------------------------------------
    #: The arch, as a watermark. "none" keeps it plain for a bank.
    ornament: str = "arch"        # arch | peacock | none
    #: Printed at the foot of every page.
    footer: str = "Prepared with Salaar · Starto India"

    # -- letterhead ---------------------------------------------------
    #: When set, this replaces the Salaar mark at the top: a founder's own business.
    letterhead: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


#: Every stack names an Indic face before falling back to a generic family, because Chrome
#: will otherwise pick a Latin font and shape Devanagari or Telugu badly.
_SERIF = ('"Fraunces", "Noto Serif", "Noto Serif Devanagari", "Noto Serif Telugu", '
          '"Noto Serif Tamil", "Noto Serif Kannada", Georgia, serif')
_SANS = ('"Inter", "Noto Sans", "Noto Sans Devanagari", "Noto Sans Telugu", '
         '"Noto Sans Tamil", "Noto Sans Kannada", "Nirmala UI", system-ui, sans-serif')
_MONO = '"JetBrains Mono", "DejaVu Sans Mono", ui-monospace, monospace'


THEMES: dict[str, Theme] = {
    # ---- the house look: for anyone, on any question -------------------
    "arch": Theme(
        id="arch", name="Arch",
        blurb="The house look. Warm paper, terracotta, the arch at the foot.",
        accent="#C34B27", paper="#FBF8F2", ink="#191310", ink_soft="#4E453E",
        rule="#E8DFD2", head_font=_SERIF, body_font=_SANS, mono_font=_MONO,
        heading_style="rule", ornament="arch", density="regular",
    ),
    # ---- a plan for a shop, a stall, a coaching centre -----------------
    "bazaar": Theme(
        id="bazaar", name="Bazaar",
        blurb="Larger type, more space. For printing and reading on paper.",
        accent="#A33B1C", paper="#FFFFFF", ink="#141010", ink_soft="#463D38",
        rule="#EFE6DC", head_font=_SERIF, body_font=_SANS, mono_font=_MONO,
        size=12.0, leading=1.72, heading_style="bar", ornament="arch",
        density="airy",
    ),
    # ---- unit economics: numbers want a different page -----------------
    "ledger": Theme(
        id="ledger", name="Ledger",
        blurb="Compact and tabular. For costs, unit economics and comparisons.",
        accent="#0D6D6A", paper="#FFFFFF", ink="#14100D", ink_soft="#4A423C",
        rule="#E2DCD4", head_font=_SANS, body_font=_SANS, mono_font=_MONO,
        size=9.6, leading=1.5, heading_style="caps", ornament="none",
        density="compact", footer="Salaar · figures are estimates unless cited",
    ),
    # ---- for the room with the term sheet ------------------------------
    "boardroom": Theme(
        id="boardroom", name="Boardroom",
        blurb="Quiet and spacious. For investors, banks and board packs.",
        accent="#1A1A1A", paper="#FFFFFF", ink="#111111", ink_soft="#555050",
        rule="#DDD9D4", head_font=_SERIF, body_font=_SANS, mono_font=_MONO,
        size=10.2, leading=1.78, heading_style="plain", ornament="none",
        density="airy",
    ),
    # ---- the founder's own paper --------------------------------------
    "letterhead": Theme(
        id="letterhead", name="Letterhead",
        blurb="Your business name at the top, plain below. For banks and suppliers.",
        accent="#7A5C3E", paper="#FFFFFF", ink="#1A1512", ink_soft="#4E453E",
        rule="#E4DACD", head_font=_SERIF, body_font=_SANS, mono_font=_MONO,
        size=10.5, leading=1.68, heading_style="rule", ornament="none",
        density="regular", footer="",
    ),
}

DEFAULT_THEME = "arch"


def get(theme_id: str | None) -> Theme:
    """A theme by id, falling back to the house look rather than failing an export."""
    return THEMES.get((theme_id or DEFAULT_THEME).strip().lower(), THEMES[DEFAULT_THEME])


def catalogue() -> list[dict]:
    """What the picker shows. Only what a person needs to choose."""
    return [
        {"id": t.id, "name": t.name, "blurb": t.blurb, "accent": t.accent,
         "ornament": t.ornament, "density": t.density}
        for t in THEMES.values()
    ]

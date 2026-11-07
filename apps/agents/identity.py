"""The emblem system.

An agent is a character, so it needs a face. A `Look` here mirrors what Open Dot calls a
"look": a motif, a body colour, an accent, a material, an eye style and an accessory —
enough to make a set of agents look like one family rather than clip-art.

Two properties matter and are worth stating plainly:

  * **The butterfly is monochrome**, so it is rendered as a *mask* and takes its colour from
    `body`. One asset, many agents.
  * **The peacock and the arch are fixed-palette artwork**, so their `body` drives the niche
    they sit in rather than recolouring the art. Pretending otherwise would produce mud.

Everything here is data. Swapping the artwork is a file replacement, never a code change.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

# Sampled from the reference artwork, not invented.
ARCH_TERRACOTTA = "#C04824"
PEACOCK_ORANGE = "#F05430"
PEACOCK_TEAL = "#008484"
PEACOCK_UMBER = "#60240C"
CREAM = "#F4E4C1"
AMBER = "#E8A33D"
INK = "#1A1410"

MOTIFS = ("arch", "butterfly", "peacock")

#: Which motifs can be recoloured, and how the browser should treat the asset.
MOTIF_RENDER = {
    "arch": "image",        # fixed artwork
    "peacock": "image",     # fixed artwork
    "butterfly": "mask",    # monochrome: recoloured with `body`
}

#: A colour reaches the stylesheet, so it is validated rather than trusted.
_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def valid_colour(value, fallback: str) -> str:
    """Return a safe hex colour. Anything else falls back, so a bad value cannot
    reach the CSS and silently break an agent's appearance."""
    if isinstance(value, str) and _HEX.match(value.strip()):
        return value.strip()
    return fallback


MATERIALS = ("matte", "glaze", "silk", "stone")
EYES = ("calm", "bright", "focused", "sleepy")
ACCESSORIES = ("none", "crest", "ring", "spark")


@dataclass
class Look:
    """The visual identity of one agent."""

    motif: str = "arch"
    body: str = ARCH_TERRACOTTA
    accent: str = CREAM
    material: str = "matte"
    eyes: str = "calm"
    accessory: str = "none"

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> Look:
        data = data or {}
        motif = data.get("motif") if data.get("motif") in MOTIFS else "arch"
        return cls(
            motif=motif,
            body=valid_colour(data.get("body"), DEFAULT_LOOKS[motif].body),
            accent=valid_colour(data.get("accent"), DEFAULT_LOOKS[motif].accent),
            material=data.get("material") if data.get("material") in MATERIALS else "matte",
            eyes=data.get("eyes") if data.get("eyes") in EYES else "calm",
            accessory=data.get("accessory") if data.get("accessory") in ACCESSORIES else "none",
        )


#: Sensible starting points, one per motif, so a new agent always looks finished.
DEFAULT_LOOKS = {
    "arch": Look(motif="arch", body=ARCH_TERRACOTTA, accent=CREAM, material="stone"),
    "butterfly": Look(motif="butterfly", body=CREAM, accent=AMBER, material="silk"),
    "peacock": Look(motif="peacock", body=PEACOCK_ORANGE, accent=PEACOCK_TEAL, material="glaze"),
}

#: The colourways the butterfly is allowed to take, so a wall stays coherent.
BUTTERFLY_COLOURWAYS = (CREAM, AMBER, PEACOCK_TEAL, ARCH_TERRACOTTA, INK)


@dataclass
class DefaultAgent:
    """One of the agents every account starts with."""

    name: str
    role: str
    purpose: str
    worker: str
    motif: str
    body: str
    accent: str
    material: str = "matte"
    tools: list[str] = field(default_factory=list)


#: The six built-ins. The motif is chosen by what the agent *does*:
#: butterfly gathers and assembles, peacock presents and announces, arch coordinates
#: and verifies — which is also the frame every emblem sits in.
DEFAULT_AGENTS: list[DefaultAgent] = [
    DefaultAgent(
        name="Coordinator", role="Coordinator",
        purpose="Breaks your goal into work, decides who does what, and assembles the answer.",
        worker="", motif="arch", body=ARCH_TERRACOTTA, accent=CREAM, material="stone",
    ),
    DefaultAgent(
        name="Research Agent", role="Research Agent",
        purpose="Finds the market evidence and competitor facts in your sources.",
        worker="retrieval", motif="butterfly", body=PEACOCK_TEAL, accent=CREAM,
        material="silk", tools=["search"],
    ),
    DefaultAgent(
        name="Finance Agent", role="Finance Agent",
        purpose="Reasons about budget, costs and unit economics inside your stated budget.",
        worker="analysis", motif="butterfly", body=ARCH_TERRACOTTA, accent=AMBER,
        material="silk", tools=["calculator"],
    ),
    DefaultAgent(
        name="Strategy Agent", role="Strategy Agent",
        purpose="Turns the evidence into positioning and a sequenced set of milestones.",
        worker="strategy", motif="peacock", body=PEACOCK_ORANGE, accent=PEACOCK_TEAL,
        material="glaze",
    ),
    DefaultAgent(
        name="Marketing Agent", role="Marketing Agent",
        purpose="Proposes concrete customer-acquisition experiments you can run this week.",
        worker="marketing", motif="peacock", body=PEACOCK_TEAL, accent=AMBER,
        material="glaze",
    ),
    DefaultAgent(
        name="Critic", role="Critic",
        purpose="Verifies the work against the goal and sends it back when it does not hold up.",
        worker="", motif="arch", body=PEACOCK_UMBER, accent=CREAM, material="stone",
    ),
]


def emblem_asset(motif: str) -> str:
    """The file the frontend should load. One slot per motif, swappable."""
    return f"./assets/emblems/{motif}.webp" if motif != "butterfly" else "./assets/emblems/butterfly.webp"

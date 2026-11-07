"""Turn an answer into something you can paste into WhatsApp.

WhatsApp uses its own marks — *bold*, _italic_ — and ignores markdown. It also has no
concept of a heading, so a heading becomes a bold line. Tables become plain lines, because
a table pasted into a chat is unreadable.
"""
from __future__ import annotations

import re


def for_whatsapp(markdown: str, *, title: str = "", link: str = "") -> str:
    """Plain, short, and readable on a phone."""
    lines_out: list[str] = []
    if title:
        lines_out.append(f"*{title.strip()}*")
        lines_out.append("")

    rows: list[list[str]] = []

    def flush_table():
        """A table pasted into a chat is unreadable. Turn rows into short lines."""
        if not rows:
            return
        for row in rows:
            cells = [c for c in row if c.strip()]
            if len(cells) >= 2:
                lines_out.append(f"• {cells[0]} — {' · '.join(cells[1:])}")
            elif cells:
                lines_out.append(f"• {cells[0]}")
        lines_out.append("")
        rows.clear()

    in_fence = False

    for raw in (markdown or "").split("\n"):
        line = raw.rstrip()

        # Never paste a code or chart block into a chat — and skip its body too, or the
        # raw JSON lands in the message.
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue

        if line.strip().startswith("|"):
            inner = line.strip().strip("|")
            if not re.fullmatch(r"[\s:|-]+", inner):     # skip the |---|---| rule
                rows.append([cell.strip() for cell in inner.split("|")])
            continue
        flush_table()

        if not line.strip():
            lines_out.append("")
            continue

        heading = re.match(r"^(#{1,4})\s+(.*)$", line.strip())
        if heading:
            lines_out.append(f"*{heading.group(2).strip()}*")
            continue

        # Bold must be protected before italic, or **x** becomes _x_: markdown bold is
        # two asterisks, WhatsApp bold is one, and italic is underscores.
        line = re.sub(r"\*\*([^*]+)\*\*", lambda m: "\x01" + m.group(1) + "\x01", line)
        line = re.sub(r"(?<![*\w])\*([^*\n]+)\*(?![*\w])", r"_\1_", line)
        line = line.replace("\x01", "*")
        line = re.sub(r"`([^`]+)`", r"\1", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
        lines_out.append(line.strip())

    flush_table()

    text = "\n".join(lines_out)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if link:
        text += f"\n\n{link}"
    return text

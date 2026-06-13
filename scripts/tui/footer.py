"""StatusFooter — the persistent app-level footer (§4).

A single Static docked at the bottom of every screen showing
`stage glyph · detail · ⏱ idle-seconds` for the currently active item. It is
mounted ONCE on the App and refreshed by the App's 1s set_interval tick (D10),
not per-screen. `footer_text` is the pure renderer (unit-tested without a UI).
"""
from __future__ import annotations

from textual.widgets import Static

from scripts.pipeline.state import ItemState

_GLYPHS = {
    "queued": "—",
    "rank": "▶",
    "enrich": "▶",
    "produce": "▶",
    "done": "✓",
    "error": "✗",
    "cancelled": "⊘",
}


def footer_text(item: ItemState | None, now: float) -> str:
    """Render the persistent footer line (pure). `now` is monotonic seconds."""
    if item is None:
        return "— idle"
    glyph = _GLYPHS.get(item.stage, "—")
    idle = int(now - item.last_update)
    detail = item.message or item.stage
    return f"{glyph} · {detail} · ⏱ {idle}s"


class StatusFooter(Static):
    """Docked-bottom status line. The App's tick calls update_status()."""

    def update_status(self, item: ItemState | None, now: float) -> None:
        self.update(footer_text(item, now))

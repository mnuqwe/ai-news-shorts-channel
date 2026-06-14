"""Screen 5 — Results. Per-item summary table; `o` opens an output folder."""
from __future__ import annotations

import subprocess
import sys

from rich.text import Text
from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Label

from scripts.pipeline.state import ItemState

_STATUS = {
    "done": "✓ done",
    "error": "✗ error",
    "cancelled": "⊘ cancelled",
}


def result_row(item: ItemState) -> tuple[str, str, str, str]:
    """Format one ItemState into the results display cells (pure)."""
    status = _STATUS.get(item.stage, item.stage)
    title = item.candidate.get("title") or "(untitled)"
    out = item.output_dir or "—"
    warn = "; ".join(item.warnings) if item.warnings else ""
    return (status, title, out, warn)


class ResultsScreen(Screen):
    BINDINGS = [
        ("o", "open", "Open output"),
        ("q", "quit", "Quit"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._row_keys: list = []

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        yield Label("Results", id="results-title")
        table = DataTable(id="results-table", cursor_type="row")
        table.add_columns("status", "title", "output", "warnings")
        yield table
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#results-table", DataTable)
        for item in self.app.run_state.queue:
            # Wrap as Rich Text so brackets in a title/warning render literally
            # instead of being parsed as console markup.
            key = table.add_row(*(Text(cell) for cell in result_row(item)))
            self._row_keys.append(key)

    def action_open(self) -> None:
        table = self.query_one("#results-table", DataTable)
        row = table.cursor_row
        if row is None or row < 0 or row >= len(self.app.run_state.queue):
            return
        item = self.app.run_state.queue[row]
        if not item.output_dir:
            return
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        try:
            subprocess.Popen([opener, item.output_dir])
        except Exception:  # noqa: BLE001 — missing opener or stale path; never crash UI
            self.notify(f"Could not open: {item.output_dir}", severity="warning")

    def action_quit(self) -> None:
        self.app.exit()

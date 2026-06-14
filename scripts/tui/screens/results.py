"""Screen 5 — Results. Per-item summary table; `o` opens an output folder."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Label

from scripts.pipeline.state import ItemState

_REPO_ROOT = Path(__file__).resolve().parents[3]
_OUTPUT_EXTS = (".png", ".mp4", ".mkv", ".webm", ".jpg")

_STATUS = {
    "done": "✓ done",
    "error": "✗ error",
    "cancelled": "⊘ cancelled",
}


def _find_output_file(out_dir: str | None) -> Path | None:
    """Find the primary output file (PNG/MP4) in the output directory."""
    if not out_dir:
        return None
    p = Path(out_dir)
    if not p.is_dir():
        return None
    for f in sorted(p.iterdir()):
        if f.suffix.lower() in _OUTPUT_EXTS and not f.name.startswith("."):
            return f
    return None


def _short_output(out_dir: str | None) -> str:
    """Show relative path + output filename instead of the full absolute path."""
    if not out_dir:
        return "—"
    p = Path(out_dir)
    try:
        rel = p.relative_to(_REPO_ROOT)
    except ValueError:
        rel = p
    output_file = _find_output_file(out_dir)
    if output_file:
        return f"{rel}/{output_file.name}"
    return str(rel)


def result_row(item: ItemState) -> tuple[str, str, str, str]:
    """Format one ItemState into the results display cells (pure)."""
    status = _STATUS.get(item.stage, item.stage)
    title = item.candidate.get("title") or "(untitled)"
    out = _short_output(item.output_dir)
    warn = "; ".join(item.warnings) if item.warnings else ""
    return (status, title, out, warn)


class ResultsScreen(Screen):
    BINDINGS = [
        Binding("o", "open", "Open output", priority=True),
        Binding("q", "quit", "Quit", priority=True),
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
            self.notify("No output directory for this item", severity="warning")
            return
        path = Path(item.output_dir)
        if not path.exists():
            self.notify(f"Path does not exist: {item.output_dir}", severity="warning")
            return
        # Open the output file directly if found, otherwise the directory
        target = _find_output_file(item.output_dir) or path
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        try:
            subprocess.Popen([opener, str(target)])
        except Exception:  # noqa: BLE001 — missing opener or stale path; never crash UI
            self.notify(f"Could not open: {target}", severity="warning")

    def action_quit(self) -> None:
        self.app.exit()

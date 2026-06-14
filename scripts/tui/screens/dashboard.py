"""Screen 4 — Batch dashboard. One row per item, sequential execution, live stall
detection driven by the App's 1s tick (refresh_rows), a per-row ProgressBar fed by
item.pct, and a real cancel that terminates the orchestrator subprocess (D8).
"""
from __future__ import annotations

import time

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Log, ProgressBar

from scripts.pipeline.state import ItemState, stall_badge

# Stages where a live ⏱ timer / progress is meaningful (worker mid-flight).
_ACTIVE_STAGES = ("rank", "enrich", "produce")

_GLYPHS = {
    "queued": "—",
    "rank": "▶",
    "enrich": "▶",
    "produce": "▶",
    "done": "✓",
    "error": "✗",
    "cancelled": "⊘",
}


def glyph_for(stage: str) -> str:
    """Status glyph for an item stage (pure)."""
    return _GLYPHS.get(stage, "—")


def timer_cell(item: ItemState, now: float, with_kind: bool = False):
    """Render the ⏱ cell for an item given `now` (monotonic seconds).

    Inactive items (done/queued/error/cancelled) -> "" (no live timer).
    Error items show their message so users can see what went wrong.
    Active items -> stall_badge text, or spinner-stand-in + message when normal.
    Returns the cell string, or (cell, kind) when with_kind=True.
    """
    if item.stage == "error":
        cell = f"✗ {item.message}" if item.message else "✗ failed"
        return (cell, "stalled") if with_kind else cell
    if item.stage not in _ACTIVE_STAGES:
        return ("", "normal") if with_kind else ""
    idle = now - item.last_update
    kind, text = stall_badge(idle)
    cell = text if text else f"● {item.message}"  # ● message when normal
    return (cell, kind) if with_kind else cell


class DashboardScreen(Screen):
    BINDINGS = [
        Binding("l", "toggle_log", "Log", priority=True),
        Binding("c", "cancel", "Cancel item", priority=True),
        Binding("q", "quit", "Quit", priority=True),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._row_keys: list = []
        self._log_visible = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with Vertical():
            table = DataTable(id="dash-table", cursor_type="row")
            table.add_columns("", "title", "format", "stage", "timer")
            yield table
            # Single shared ProgressBar for the active item (§4 / D10).
            bar = ProgressBar(total=100, id="dash-progress", show_eta=False)
            yield bar
            log = Log(id="dash-log")
            log.display = False
            yield log
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#dash-table", DataTable)
        for item in self.app.run_state.queue:
            key = table.add_row(*self._row_cells(item, time.monotonic()))
            self._row_keys.append(key)
        # Render once immediately; the App's 1s tick drives subsequent refreshes.
        self.refresh_rows(time.monotonic())

    def _row_cells(self, item: ItemState, now: float) -> tuple[Text, Text, Text, Text, Text]:
        # Wrap as Rich Text so brackets in a title (e.g. Reddit "[D]" tags) and the
        # glyph cells render literally instead of being parsed as console markup.
        title = item.candidate.get("title") or "(untitled)"
        if len(title) > 40:
            title = title[:39] + "…"
        return (
            Text(glyph_for(item.stage)),
            Text(title),
            Text(item.format or "?"),
            Text(item.stage),
            Text(str(timer_cell(item, now=now))),
        )

    def refresh_rows(self, now: float) -> None:
        """Called by AutopilotApp._app_tick every 1s. One subtraction per item (§5.3)."""
        table = self.query_one("#dash-table", DataTable)
        for key, item in zip(self._row_keys, self.app.run_state.queue):
            cells = self._row_cells(item, now)
            for col, value in zip(table.columns, cells):
                table.update_cell(key, col, value)
        self._update_progress()
        active = self._active_item()
        if active is not None and self._log_visible:
            self.query_one("#dash-log", Log).write_line(active.message)

    def _update_progress(self) -> None:
        """Drive the ProgressBar from the active item's pct; pulse if indeterminate."""
        bar = self.query_one("#dash-progress", ProgressBar)
        active = self._active_item()
        if active is None:
            bar.update(total=100, progress=0)
            return
        if active.pct is None:
            # Indeterminate stage (produce subprocess) -> pulse.
            bar.update(total=None)
        else:
            bar.update(total=100, progress=int(active.pct * 100))

    def _active_item(self) -> ItemState | None:
        for item in self.app.run_state.queue:
            if item.stage in _ACTIVE_STAGES:
                return item
        return None

    def _active_index(self) -> int | None:
        for i, item in enumerate(self.app.run_state.queue):
            if item.stage in _ACTIVE_STAGES:
                return i
        return None

    def action_toggle_log(self) -> None:
        self._log_visible = not self._log_visible
        self.query_one("#dash-log", Log).display = self._log_visible

    def action_cancel(self) -> None:
        """c — cancel the active item: flip its label AND fire the cancel Event so
        produce() terminates the orchestrator subprocess (D8)."""
        idx = self._active_index()
        if idx is None:
            return
        item = self.app.run_state.queue[idx]
        item.stage = "cancelled"
        item.warnings.append("cancelled by user")
        # App sets the item's cancel_event (produce -> proc.terminate) + cancels the group.
        self.app.request_cancel(idx)

    def action_quit(self) -> None:
        self.app.exit()

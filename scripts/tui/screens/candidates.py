"""Screen 2 — Candidate pool. Multi-select the deduped, engagement-sorted pool."""
from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Header, Label


def candidate_row(c: dict, selected: bool) -> tuple[str, str, str, str, str]:
    """Format one candidate dict into the 5 display cells (pure)."""
    sel = "[x]" if selected else "[ ]"
    score = str(int(c.get("score") or 0))
    mtype = c.get("media_type") or "none"
    source = c.get("source_handle") or ""
    title = c.get("title") or "(untitled)"
    if len(title) > 60:
        title = title[:59] + "…"
    return (sel, score, mtype, source, title)


def _row_cells(c: dict, selected: bool) -> tuple[Text, Text, Text, Text, Text]:
    """Wrap candidate_row's strings as Rich Text so brackets (the '[x]' checkbox,
    and Reddit tags like '[D]'/'[R]') render literally instead of being parsed as
    Rich console markup (which would make '[x]' disappear)."""
    return tuple(Text(cell) for cell in candidate_row(c, selected))


class CandidatesScreen(Screen):
    BINDINGS = [
        ("space", "toggle", "Toggle"),
        ("a", "select_all", "All"),
        Binding("enter", "queue", "Queue selection", priority=True),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._selected: set[int] = set()
        self._row_keys: list = []  # DataTable row keys, index-aligned to candidates

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        yield Label("Scanning sources…", id="cand-status")
        table = DataTable(id="cand-table", cursor_type="row")
        table.add_columns("sel", "score", "type", "source", "title")
        yield table
        yield Footer()

    def set_status(self, message: str) -> None:
        self.query_one("#cand-status", Label).update(message)

    def load_candidates(self, candidates: list[dict]) -> None:
        table = self.query_one("#cand-table", DataTable)
        table.clear()
        self._row_keys = []
        self._selected = set()
        for i, c in enumerate(candidates):
            key = table.add_row(*_row_cells(c, selected=False))
            self._row_keys.append(key)
        self.set_status(f"{len(candidates)} candidates — space to select, enter to queue")

    def _refresh_row(self, idx: int) -> None:
        table = self.query_one("#cand-table", DataTable)
        c = self.app.run_state.candidates[idx]
        cells = _row_cells(c, selected=idx in self._selected)
        key = self._row_keys[idx]
        for col, value in zip(table.columns, cells):
            table.update_cell(key, col, value)

    def _cursor_index(self) -> int | None:
        table = self.query_one("#cand-table", DataTable)
        row = table.cursor_row
        if row is None or row < 0 or row >= len(self._row_keys):
            return None
        return row

    def action_toggle(self) -> None:
        idx = self._cursor_index()
        if idx is None:
            return
        if idx in self._selected:
            self._selected.discard(idx)
        else:
            self._selected.add(idx)
        self._refresh_row(idx)

    def action_select_all(self) -> None:
        self._selected = set(range(len(self._row_keys)))
        for idx in range(len(self._row_keys)):
            self._refresh_row(idx)

    def action_queue(self) -> None:
        indices = sorted(self._selected) or (
            [self._cursor_index()] if self._cursor_index() is not None else []
        )
        if not indices:
            self.set_status("select at least one post (space), then enter")
            return
        self.app.queue_and_setup(indices)

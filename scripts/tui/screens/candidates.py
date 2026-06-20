"""Screen 2 — Candidate pool. Multi-select the deduped, engagement-sorted pool."""
from __future__ import annotations

import webbrowser

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen, Screen
from textual.widgets import DataTable, Footer, Header, Label, Static

from scripts.pipeline.ranking import hard_filter


def _eligibility_summary(candidate: dict, templates: list) -> str:
    """Count eligible templates per format: '4C 2V' = 4 carousel, 2 video."""
    carousel_ok, _ = hard_filter(candidate, templates, "carousel")
    video_ok, _ = hard_filter(candidate, templates, "video")
    return f"{len(carousel_ok)}C {len(video_ok)}V"


def candidate_row(c: dict, selected: bool, templates: list | None = None) -> tuple[str, ...]:
    """Format one candidate dict into display cells (pure)."""
    sel = "[x]" if selected else "[ ]"
    score = str(int(c.get("score") or 0))
    mtype = c.get("media_type") or "none"
    source = c.get("source_handle") or ""
    title = c.get("title") or "(untitled)"
    if len(title) > 60:
        title = title[:59] + "…"
    elig = _eligibility_summary(c, templates) if templates else ""
    return (sel, score, mtype, elig, source, title)


def _row_cells(c: dict, selected: bool, templates: list | None = None) -> tuple[Text, ...]:
    """Wrap candidate_row's strings as Rich Text so brackets (the '[x]' checkbox,
    and Reddit tags like '[D]'/'[R]') render literally instead of being parsed as
    Rich console markup (which would make '[x]' disappear)."""
    cells = candidate_row(c, selected, templates)
    result = []
    for i, cell in enumerate(cells):
        # elig column (index 3): red when 0C 0V, green when both > 0
        if i == 3 and cell:
            if cell == "0C 0V":
                result.append(Text(cell, style="red"))
            else:
                result.append(Text(cell, style="green"))
        else:
            result.append(Text(cell))
    return tuple(result)


_HELP_CONTENT = """\
[bold]Column Guide[/bold]

[bold]sel[/bold]     Selection checkbox — [x] = selected, [ ] = not selected
[bold]score[/bold]   Reddit upvotes (engagement). Higher = more viral.
[bold]type[/bold]    Media type: image, video, or none (text-only post)
[bold]elig[/bold]    Template eligibility — how many templates can render this post
[bold]source[/bold]  Which subreddit this was scraped from
[bold]title[/bold]   Post headline (truncated to 60 chars)

[bold]Eligibility (elig column)[/bold]

  [green]4C 2V[/green]  = 4 Carousel + 2 Video templates eligible
  [red]0C 0V[/red]  = no templates can use this post (skip it)

  [bold]Carousel[/bold] = multi-slide static images (for Instagram carousels)
  [bold]Video[/bold]    = rendered motion video (for Reels / YouTube Shorts)

  A post needs media (image/screenshot) for most templates.
  Posts with type=none and no screenshot show [red]0C 0V[/red].

[bold]Key Bindings[/bold]

  space   Toggle select on current row
  a       Select all
  g       AI group suggestions (press again to cycle groups)
  l       Open post URL in browser
  enter   Queue selected posts for processing
  ?       This help popup
  escape  Close this popup
"""


class GroupingScreen(ModalScreen):
    BINDINGS = [
        Binding("escape", "abort", "Abort", priority=True),
    ]
    DEFAULT_CSS = """
    GroupingScreen {
        align: center middle;
    }
    #grouping-box {
        width: 50;
        height: 7;
        background: $surface;
        border: thick $accent;
        padding: 1 2;
        text-align: center;
    }
    """

    def compose(self) -> ComposeResult:
        with Vertical(id="grouping-box"):
            yield Static("[bold red]\\[x] esc[/bold red]\n\n⏳ AI is finding thematic groups…\n\nPlease wait.")

    def action_abort(self) -> None:
        self.app.workers.cancel_group(self.app, "grouping")
        self.app.pop_screen()


class HelpScreen(ModalScreen):
    BINDINGS = [
        Binding("escape", "dismiss", "Close", priority=True),
        Binding("question_mark", "dismiss", "Close", priority=True),
    ]
    DEFAULT_CSS = """
    HelpScreen {
        align: center middle;
    }
    #help-box {
        width: 70;
        max-height: 80%;
        background: $surface;
        border: thick $accent;
        padding: 1 2;
    }
    """

    def compose(self) -> ComposeResult:
        with Vertical(id="help-box"):
            yield Static(_HELP_CONTENT)

    def action_dismiss(self) -> None:
        self.app.pop_screen()


class CandidatesScreen(Screen):
    BINDINGS = [
        ("space", "toggle", "Toggle"),
        ("a", "select_all", "All"),
        ("g", "suggest_groups", "Groups"),
        ("l", "open_link", "Open link"),
        ("question_mark", "help", "Help"),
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
        table.add_columns("sel", "score", "type", "elig", "source", "title")
        yield table
        yield Footer()

    def set_status(self, message: str) -> None:
        self.query_one("#cand-status", Label).update(message)

    def load_candidates(self, candidates: list[dict]) -> None:
        table = self.query_one("#cand-table", DataTable)
        table.clear()
        self._row_keys = []
        self._selected = set()
        templates = self.app.run_state.templates
        for i, c in enumerate(candidates):
            key = table.add_row(*_row_cells(c, selected=False, templates=templates))
            self._row_keys.append(key)
        self.set_status(f"{len(candidates)} candidates — space to select, enter to queue")

    def _refresh_row(self, idx: int) -> None:
        table = self.query_one("#cand-table", DataTable)
        c = self.app.run_state.candidates[idx]
        templates = self.app.run_state.templates
        cells = _row_cells(c, selected=idx in self._selected, templates=templates)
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

    def action_open_link(self) -> None:
        idx = self._cursor_index()
        if idx is None:
            return
        c = self.app.run_state.candidates[idx]
        url = c.get("url")
        if url:
            webbrowser.open(url)
        else:
            self.set_status("no URL for this post")

    def action_help(self) -> None:
        self.app.push_screen(HelpScreen())

    def action_suggest_groups(self) -> None:
        """g — ask AI to cluster candidates into themed groups. Press again to cycle."""
        if hasattr(self, "_groups") and self._groups:
            self._current_group = (self._current_group + 1) % len(self._groups)
            self._select_group(self._current_group)
            return

        self.app.push_screen(GroupingScreen())

        app = self.app

        def _run():
            from scripts.pipeline.grouping import suggest_groups
            candidates = app.run_state.candidates
            groups = suggest_groups(candidates)
            app.call_from_thread(self._on_groups_ready, groups)

        app.run_worker(_run, thread=True, exclusive=True, group="grouping")

    def _on_groups_ready(self, groups: list[dict]) -> None:
        """Dismiss the blocking modal and show results."""
        if isinstance(self.app.screen, GroupingScreen):
            self.app.pop_screen()
        self._show_groups(groups)

    def _show_groups(self, groups: list[dict]) -> None:
        if not groups:
            self.set_status("No natural groups found — posts are diverse enough to stand alone")
            return
        # Auto-select the posts in the first group and show all group options
        lines = []
        for i, g in enumerate(groups):
            ids = g.get("post_ids", [])
            lines.append(f"[bold]{i+1}. {g.get('title', '?')}[/bold] ({len(ids)} posts)")
        self.set_status(
            f"Found {len(groups)} groups — selecting group 1. Press g again to cycle."
        )
        # Store groups for cycling
        self._groups = groups
        self._current_group = 0
        self._select_group(0)

    def _select_group(self, group_idx: int) -> None:
        """Select all posts belonging to a group."""
        if not hasattr(self, "_groups") or not self._groups:
            return
        group = self._groups[group_idx]
        post_ids = set(group.get("post_ids", []))
        self._selected = set()
        for i, c in enumerate(self.app.run_state.candidates):
            if c.get("id") in post_ids:
                self._selected.add(i)
        for idx in range(len(self._row_keys)):
            self._refresh_row(idx)
        title = group.get("title", "?")
        n = len(self._selected)
        total = len(self._groups)
        self.set_status(
            f"Group {group_idx+1}/{total}: \"{title}\" ({n} posts selected) — "
            f"g=next group, enter=queue"
        )
        # Record the group as a real roundup spec (rendered as ONE carousel).
        self.app.confirm_group(title, list(group.get("post_ids", [])))

    def action_queue(self) -> None:
        indices = sorted(self._selected) or (
            [self._cursor_index()] if self._cursor_index() is not None else []
        )
        if not indices:
            self.set_status("select at least one post (space), then enter")
            return
        # If 2+ posts are selected manually and none already belong to a confirmed
        # group, try to find a theme and record it as a roundup. Quick Claude call
        # (~2s) — acceptable since the user just hit enter.
        selected = [self.app.run_state.candidates[i] for i in indices]
        selected_ids = {c.get("id") for c in selected}
        already_grouped = any(
            set(g.member_ids) & selected_ids for g in self.app.run_state.groups
        )
        if len(indices) >= 2 and not already_grouped:
            try:
                from scripts.pipeline.grouping import find_theme
                theme = find_theme(selected)
                if theme and theme.get("title"):
                    self.app.confirm_group(theme["title"],
                                           [c.get("id") for c in selected])
            except Exception:
                pass
        self.app.queue_and_setup(indices)

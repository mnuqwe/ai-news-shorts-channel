"""Screen 1 — Start / Sources.

Toggle Reddit subs, RSS, and a pasted URL; press START to launch discovery.
`+` adds a subreddit, `-` removes the highlighted one. Changes persist to
data/tui_sources.yaml so they survive across sessions.
"""
from __future__ import annotations

from pathlib import Path

import yaml
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Button, Checkbox, Footer, Header, Input, Label, SelectionList
from textual.widgets.selection_list import Selection

REPO_ROOT = Path(__file__).resolve().parents[3]  # .../ai-news-shorts-channel
TUI_SOURCES_PATH = REPO_ROOT / "data" / "tui_sources.yaml"


def assemble_sources(
    reddit_subs: list[str],
    rss_enabled: bool,
    pasted_url: str,
    pasted_urls: list[str] | None = None,
) -> dict:
    """Build the engine `sources` dict (Screen-1 contract).

    Returns {"reddit_subs": [...], "rss_feeds": bool, "pasted_url": str|None,
             "pasted_urls": [str, ...]}.
    """
    url = (pasted_url or "").strip()
    urls = [u.strip() for u in (pasted_urls or []) if u.strip()]
    return {
        "reddit_subs": list(reddit_subs),
        "rss_feeds": bool(rss_enabled),
        "pasted_url": url or None,
        "pasted_urls": urls,
    }


def _load_tui_sources() -> list[str]:
    """Read subreddits from data/tui_sources.yaml; fall back to sources.yaml tiers."""
    if TUI_SOURCES_PATH.is_file():
        try:
            data = yaml.safe_load(TUI_SOURCES_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                subs = data.get("subreddits")
                if isinstance(subs, list) and subs:
                    out = []
                    for s in subs:
                        s = str(s).strip()
                        if s:
                            out.append(s if s.startswith("r/") else f"r/{s}")
                    if out:
                        return out
        except (OSError, yaml.YAMLError):
            pass
    return _subreddits_from_catalog()


def _subreddits_from_catalog() -> list[str]:
    """Extract reddit handles from the tiered sources.yaml catalog."""
    path = REPO_ROOT / "sources.yaml"
    fallback = ["r/LocalLLaMA", "r/MachineLearning", "r/singularity"]
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return fallback
    if not isinstance(data, dict):
        return fallback
    out: list[str] = []
    for tier in ("hot", "warm", "cold"):
        entries = data.get(tier)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, dict) and entry.get("source") == "reddit":
                handle = entry.get("handle", "")
                if handle:
                    out.append(handle if handle.startswith("r/") else f"r/{handle}")
    return out or fallback


def _save_tui_sources(subreddits: list[str]) -> None:
    """Persist the subreddit list to data/tui_sources.yaml."""
    TUI_SOURCES_PATH.parent.mkdir(parents=True, exist_ok=True)
    content = (
        "# Subreddits managed by the TUI — persisted across sessions.\n"
        "# Edit here or add/remove via the Start screen (+ / - keys).\n"
        "subreddits:\n"
    )
    for s in subreddits:
        content += f"  - {s}\n"
    TUI_SOURCES_PATH.write_text(content, encoding="utf-8")


def default_subreddits() -> list[str]:
    """Public API used by tests and the screen — delegates to _load_tui_sources."""
    return _load_tui_sources()


class StartScreen(Screen):
    BINDINGS = [
        Binding("enter", "start", "Start"),
        Binding("minus", "remove_sub", "Remove sub", priority=True),
    ]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        subs = default_subreddits()
        with Vertical(id="start-body"):
            yield Label("Sources", id="start-title")
            yield Label("Reddit subreddits (space=toggle, enter in input=add, -=remove):")
            yield SelectionList[str](
                *[Selection(s, s, True) for s in subs],
                id="sub-list",
            )
            yield Input(placeholder="Type subreddit to add (e.g. r/artificial)", id="add-sub-input")
            yield Checkbox("Include RSS (latest data/raw/*.jsonl)", value=False, id="rss-toggle")
            yield Label("URLs (paste link + enter to add, each becomes a candidate):")
            yield SelectionList[str](id="url-list")
            yield Input(placeholder="Paste URL (Reddit post, article, etc.)", id="url-input")
            yield Button("▶ START", variant="success", id="start-btn")
        yield Footer()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "add-sub-input":
            event.stop()
            self._add_sub_from_input()
        elif event.input.id == "url-input":
            event.stop()
            self._add_url_from_input()

    def action_add_sub(self) -> None:
        self._add_sub_from_input()

    def _add_sub_from_input(self) -> None:
        inp = self.query_one("#add-sub-input", Input)
        raw = inp.value.strip()
        if not raw:
            return
        sub = raw if raw.startswith("r/") else f"r/{raw}"
        sub_list = self.query_one("#sub-list", SelectionList)
        existing = {sub_list.get_option_at_index(i).value for i in range(sub_list.option_count)}
        if sub in existing:
            inp.value = ""
            return
        sub_list.add_option(Selection(sub, sub, True))
        inp.value = ""
        self._persist_subs()

    def action_remove_sub(self) -> None:
        sub_list = self.query_one("#sub-list", SelectionList)
        idx = sub_list.highlighted
        if idx is None or idx < 0 or idx >= sub_list.option_count:
            return
        sub_list.remove_option_at_index(idx)
        self._persist_subs()

    def _persist_subs(self) -> None:
        """Save current subreddit list to disk."""
        sub_list = self.query_one("#sub-list", SelectionList)
        subs = [sub_list.get_option_at_index(i).value for i in range(sub_list.option_count)]
        _save_tui_sources(subs)

    def _add_url_from_input(self) -> None:
        inp = self.query_one("#url-input", Input)
        raw = inp.value.strip()
        if not raw or not (raw.startswith("http://") or raw.startswith("https://")):
            return
        url_list = self.query_one("#url-list", SelectionList)
        existing = {url_list.get_option_at_index(i).value for i in range(url_list.option_count)}
        if raw in existing:
            inp.value = ""
            return
        label = raw[:60] + "…" if len(raw) > 60 else raw
        url_list.add_option(Selection(label, raw, True))
        inp.value = ""

    def action_start(self) -> None:
        focused = self.app.focused
        if isinstance(focused, Input) and focused.id == "add-sub-input":
            raw = self.query_one("#add-sub-input", Input).value.strip()
            if raw:
                self._add_sub_from_input()
                return
        if isinstance(focused, Input) and focused.id == "url-input":
            raw = self.query_one("#url-input", Input).value.strip()
            if raw:
                self._add_url_from_input()
                return
        self._start()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "start-btn":
            self._start()

    def _start(self) -> None:
        sub_list = self.query_one("#sub-list", SelectionList)
        url_list = self.query_one("#url-list", SelectionList)
        rss = self.query_one("#rss-toggle", Checkbox)
        try:
            urls = list(url_list.selected)
        except Exception:
            urls = []
        sources = assemble_sources(
            reddit_subs=list(sub_list.selected),
            rss_enabled=bool(rss.value),
            pasted_url="",
            pasted_urls=urls,
        )
        self.app.begin_discovery(sources)

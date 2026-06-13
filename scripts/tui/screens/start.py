"""Screen 1 — Start / Sources.

Toggle Reddit subs, RSS, and a pasted URL; press START to launch discovery.
`assemble_sources` is the pure helper (unit-tested without a terminal).
"""
from __future__ import annotations

from pathlib import Path

import yaml
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import Button, Checkbox, Footer, Header, Input, Label, SelectionList
from textual.widgets.selection_list import Selection

REPO_ROOT = Path(__file__).resolve().parents[3]  # .../ai-news-shorts-channel


def assemble_sources(
    reddit_subs: list[str],
    rss_enabled: bool,
    pasted_url: str,
) -> dict:
    """Build the engine `sources` dict (Screen-1 contract).

    Returns {"reddit_subs": [...], "rss_feeds": bool, "pasted_url": str|None}.
    A blank/whitespace URL becomes None.
    """
    url = (pasted_url or "").strip()
    return {
        "reddit_subs": list(reddit_subs),
        "rss_feeds": bool(rss_enabled),
        "pasted_url": url or None,
    }


def default_subreddits() -> list[str]:
    """Read subreddit handles from sources.yaml; fall back to a small default set.

    Accepts either a top-level `subreddits:` list or a `reddit:` mapping; any
    read/parse failure degrades to the default list (never raises).
    """
    path = REPO_ROOT / "sources.yaml"
    fallback = ["r/LocalLLaMA", "r/MachineLearning", "r/singularity"]
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return fallback
    if not isinstance(data, dict):
        return fallback
    subs = data.get("subreddits")
    if not isinstance(subs, list):
        reddit = data.get("reddit")
        subs = reddit.get("subreddits") if isinstance(reddit, dict) else None
    if not isinstance(subs, list) or not subs:
        return fallback
    out: list[str] = []
    for s in subs:
        s = str(s).strip()
        if not s:
            continue
        out.append(s if s.startswith("r/") else f"r/{s}")
    return out or fallback


class StartScreen(Screen):
    BINDINGS = [("enter", "start", "Start")]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        subs = default_subreddits()
        with Vertical(id="start-body"):
            yield Label("Sources", id="start-title")
            yield Label("Reddit subreddits (space to toggle):")
            yield SelectionList[str](
                *[Selection(s, s, True) for s in subs],
                id="sub-list",
            )
            yield Checkbox("Include RSS (latest data/raw/*.jsonl)", value=False, id="rss-toggle")
            yield Input(placeholder="Paste a URL (optional)", id="url-input")
            yield Button("▶ START", variant="success", id="start-btn")
        yield Footer()

    def action_start(self) -> None:
        self._start()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "start-btn":
            self._start()

    def _start(self) -> None:
        sub_list = self.query_one("#sub-list", SelectionList)
        rss = self.query_one("#rss-toggle", Checkbox)
        url = self.query_one("#url-input", Input)
        sources = assemble_sources(
            reddit_subs=list(sub_list.selected),
            rss_enabled=bool(rss.value),
            pasted_url=url.value,
        )
        # Delegate to the app: store sources, run discovery worker, advance.
        self.app.begin_discovery(sources)

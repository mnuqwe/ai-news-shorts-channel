"""Screen 3 — Per-item setup: format + ratio + slide-count form, AI-ranked picker.

Loops once per queued item. Format + ratio are fixed BEFORE hard_filter/rank run
(§3.2 / D10), so hard_filter sees the same fmt/ratio produce() will use. Rejected
templates are shown greyed with reason; `?` shows the highlighted reject's reason.
Soft-rank runs in a worker with its OWN report sink (updates #rank-status via
call_from_thread). The OptionList only offers eligible templates, so an override
can never select a failing template.
"""
from __future__ import annotations

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import (
    Footer,
    Header,
    Input,
    Label,
    OptionList,
    RadioButton,
    RadioSet,
)
from textual.widgets.option_list import Option

from scripts.pipeline.ranking import hard_filter, rank_templates
from scripts.pipeline.state import ItemState


def ranked_label(r: dict) -> str:
    """Label for an eligible, ranked template option (pure)."""
    base = f"{r['template']}  ({float(r['score']):.1f})"
    reason = r.get("reason")
    return f"{base}  — {reason}" if reason else base


def rejected_label(template_name: str, reason: str) -> str:
    """Greyed label for a hard-filtered (rejected) template (pure)."""
    return f"✗ {template_name} — {reason}"


class SetupScreen(Screen):
    BINDINGS = [
        Binding("enter", "confirm", "Confirm", priority=True),
        ("s", "skip", "Skip item"),
        ("b", "back", "Back"),
        ("escape", "back", "Back"),
        ("question_mark", "explain", "Why greyed?"),
    ]

    def __init__(self, item: ItemState, index: int) -> None:
        super().__init__()
        self.item = item
        self.index = index
        self._rankings: list[dict] = []
        self._rejected: list[tuple] = []  # [(Template, reason), ...]

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        title = self.item.candidate.get("title") or "(untitled)"
        with Vertical(id="setup-body"):
            yield Label(f"Item {self.index + 1}: {title}", id="setup-title")
            with Horizontal():
                with RadioSet(id="fmt"):
                    yield RadioButton("carousel", value=True, id="fmt-carousel")
                    yield RadioButton("video", id="fmt-video")
                with RadioSet(id="ratio"):
                    yield RadioButton("vertical", value=True, id="ratio-vertical")
                    yield RadioButton("portrait", id="ratio-portrait")
                    yield RadioButton("square", id="ratio-square")
            # Slide count (carousel only; writes total_slides into the produce config).
            yield Label("Slides (carousel only):")
            yield Input(value="3", id="slide-count")
            yield Label("⏳ RANKING TEMPLATES — please wait…", id="rank-status")
            yield OptionList(id="template-picker")
            yield Label("", id="rejected-list")
            yield Label("", id="reject-detail")
        yield Footer()

    def on_mount(self) -> None:
        self._rank_worker()

    def _chosen_fmt(self) -> str:
        fmt_set = self.query_one("#fmt", RadioSet)
        pressed = fmt_set.pressed_button
        return pressed.label.plain if pressed else "carousel"

    def _chosen_ratio(self) -> str:
        ratio_set = self.query_one("#ratio", RadioSet)
        pressed = ratio_set.pressed_button
        return pressed.label.plain if pressed else "vertical"

    def _slide_count(self) -> int | None:
        """Slide count, carousel only; None for video. Defaults to 3, min 1."""
        if self._chosen_fmt() != "carousel":
            return None
        raw = self.query_one("#slide-count", Input).value.strip()
        try:
            return max(1, int(raw))
        except ValueError:
            return 3

    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        # Re-rank whenever format OR ratio changes (§3.2: ratio fixed before rank).
        if event.radio_set.id in ("fmt", "ratio"):
            # Clear stale results immediately so it's obvious a re-rank is in progress.
            self._rankings = []
            picker = self.query_one("#template-picker", OptionList)
            picker.clear_options()
            self.query_one("#rank-status", Label).update(
                f"⏳ RE-RANKING for {self._chosen_fmt()} / {self._chosen_ratio()}…"
            )
            self.query_one("#rejected-list", Label).update("")
            self._rank_worker()

    def _rank_report(self):
        """SetupScreen's OWN report sink — updates #rank-status (critic major fix).

        rank_templates emits ('rank','scoring N…',None) then
        ('rank','ranked: <top>',1.0); both land on the rank-status label.
        """
        def report(stage: str, message: str, pct=None) -> None:
            self.app.call_from_thread(self._set_rank_status, message)

        return report

    def _set_rank_status(self, message: str) -> None:
        self.query_one("#rank-status", Label).update(f"⏳ {message}")

    def _rank_worker(self):
        fmt = self._chosen_fmt()
        ratio = self._chosen_ratio()
        cache_key = (self.item.candidate.get("id", ""), fmt, ratio)

        # Check cache: avoids re-calling Claude when navigating back with the
        # same candidate + format + ratio combination.
        cached = self.app.run_state.rank_cache.get(cache_key)
        if cached is not None:
            rankings, rejected = cached
            self._on_ranked(rankings, rejected)
            return

        def _run():
            templates = self.app.run_state.templates
            eligible, rejected = hard_filter(self.item.candidate, templates, fmt, ratio)
            report = self._rank_report()
            rankings = rank_templates(self.item.candidate, eligible, fmt, report)
            self.app.run_state.rank_cache[cache_key] = (rankings, rejected)
            self.app.call_from_thread(self._on_ranked, rankings, rejected)

        self.app.run_worker(_run, thread=True, exclusive=True, group="rank")

    def _on_ranked(self, rankings: list[dict], rejected: list) -> None:
        self._rankings = rankings
        self._rejected = rejected
        picker = self.query_one("#template-picker", OptionList)
        picker.clear_options()
        for r in rankings:
            picker.add_option(Option(ranked_label(r), id=r["template"]))
        if rankings:
            picker.highlighted = 0  # top pre-selected
        status = self.query_one("#rank-status", Label)
        status.update(f"✓ {len(rankings)} templates ranked — ↑↓ override, enter confirm, ? why greyed, b back")
        rej_lines = [rejected_label(t.name, reason) for (t, reason) in rejected]
        self.query_one("#rejected-list", Label).update("\n".join(rej_lines))

    def _selected_template(self) -> str | None:
        picker = self.query_one("#template-picker", OptionList)
        idx = picker.highlighted
        if idx is None or idx < 0 or idx >= len(self._rankings):
            return None
        return self._rankings[idx]["template"]

    def action_confirm(self) -> None:
        if not self._rankings:
            self.query_one("#rank-status", Label).update(
                "⚠ Still ranking — cannot confirm yet. Please wait…"
            )
            return
        name = self._selected_template()
        if name is None:
            self.query_one("#rank-status", Label).update("no eligible template — press s to skip")
            return
        self.app.setup_confirmed(
            self._chosen_fmt(),
            self._chosen_ratio(),
            name,
            self._slide_count(),
        )

    def action_skip(self) -> None:
        self.app.setup_skipped()

    def action_back(self) -> None:
        """Go back to the Candidates screen to change selection."""
        self.app.setup_back()

    def action_explain(self) -> None:
        """? — show the first rejected template's filter reason (§4 / D10)."""
        if not self._rejected:
            self.query_one("#reject-detail", Label).update("no greyed templates")
            return
        template, reason = self._rejected[0]
        self.query_one("#reject-detail", Label).update(f"{template.name}: {reason}")

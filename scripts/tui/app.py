"""AutopilotApp — Textual application shell.

Owns the RunState, mounts the persistent status footer (§4), loads the template
registry once, wires background workers for the heavy engine stages, runs a 1s
tick (stall detection + footer refresh), and routes between the five linear
screens. The `engine` attr is injectable (default = the real pipeline.engine)
so Pilot smoke tests can stub it; `initial_args` is the argparse.Namespace that
Group F's autopilot.py passes (or None). (D5)
"""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

log = logging.getLogger("tui.app")

from textual.app import App, ComposeResult

from scripts.pipeline import engine as _real_engine
from scripts.pipeline.registry import load_templates
from scripts.tui.footer import StatusFooter
from scripts.tui.reporting import make_report
from scripts.tui.run_state import GroupSpec, RunState
from scripts.tui.screens.candidates import CandidatesScreen
from scripts.tui.screens.dashboard import DashboardScreen
from scripts.tui.screens.results import ResultsScreen
from scripts.tui.screens.setup import SetupScreen
from scripts.tui.screens.start import StartScreen

# Active stages used for the persistent footer's "current item" lookup.
_ACTIVE_STAGES = ("rank", "enrich", "produce")


class AutopilotApp(App):
    CSS = """
    Screen { align: center top; }
    #start-body, #setup-body { padding: 1 2; }
    #start-title, #setup-title, #results-title { text-style: bold; }
    #url-list { max-height: 4; }
    StatusFooter { dock: bottom; height: 1; background: $panel; color: $text; }
    .stalled { color: red; }
    .working { color: yellow; }
    """
    TITLE = "Autopilot"

    def __init__(self, engine=None, initial_args=None) -> None:
        super().__init__()
        # engine: the pipeline.engine module (or a stub in tests); default = real.
        self.engine = engine if engine is not None else _real_engine
        # initial_args: argparse.Namespace from autopilot.py (Group F), or None.
        self.initial_args = initial_args
        self.run_state = RunState()
        self._setup_index = 0          # which queue item Screen 3 is configuring
        self._cancel_events: dict[int, threading.Event] = {}  # queue index -> Event (D8)

    def compose(self) -> ComposeResult:
        # The persistent footer is mounted on the App so it spans all screens (§4).
        yield StatusFooter("— idle", id="status-footer")

    def on_mount(self) -> None:
        # Load the template registry ONCE (cached on RunState) so screens never
        # re-glob renderer/templates/ per item.
        try:
            self.run_state.templates = load_templates(Path(self.engine.TEMPLATES_DIR))
        except Exception:  # noqa: BLE001 — never let a registry hiccup block boot
            self.run_state.templates = []
        # One tick: stall detection on the dashboard + persistent footer refresh.
        self.set_interval(1.0, self._app_tick)
        self.push_screen(StartScreen())

    # ---- persistent footer + stall tick (§4 / §5.3 / D10) ----------------
    def _active_item(self):
        for item in self.run_state.queue:
            if item.stage in _ACTIVE_STAGES:
                return item
        return None

    def _app_tick(self) -> None:
        now = time.monotonic()
        footer = self.query_one("#status-footer", StatusFooter)
        footer.update_status(self._active_item(), now)
        # Let the dashboard refresh its own rows on the same beat.
        scr = self.screen
        if isinstance(scr, DashboardScreen):
            scr.refresh_rows(now)

    # ---- Screen 1 -> discovery ------------------------------------------
    def begin_discovery(self, sources: dict) -> None:
        self.run_state.sources = sources
        self.push_screen(CandidatesScreen())
        self._discover_worker(sources)

    def _discover_worker(self, sources: dict):
        app = self

        def _run():
            report = app._discovery_report()
            candidates = app.engine.discover(sources, report)
            app.auto_cluster(candidates)   # background thread — blocking LLM call OK here
            app.call_from_thread(app._on_candidates, candidates)

        app.run_worker(_run, thread=True, exclusive=True, group="discover")

    def _discovery_report(self):
        app = self

        def report(stage: str, message: str, pct=None) -> None:
            app.call_from_thread(app._discovery_status, message)

        return report

    def _discovery_status(self, message: str) -> None:
        scr = self.screen
        if isinstance(scr, CandidatesScreen):
            scr.set_status(message)

    def _on_candidates(self, candidates: list[dict]) -> None:
        self.run_state.candidates = candidates
        if isinstance(self.screen, CandidatesScreen):
            self.screen.load_candidates(candidates)

    def auto_cluster(self, candidates: list[dict]) -> None:
        """Best-effort: suggest themed roundups from the discovered pool. Records
        GroupSpecs the user can keep, ignore, or override via 'g'. Fail-open: any
        error leaves groups empty (everything renders solo)."""
        try:
            from scripts.pipeline import grouping
            suggested = grouping.suggest_groups(candidates) or []
            self.run_state.groups = [
                GroupSpec(title=g.get("title", "Top News"),
                          member_ids=list(g.get("post_ids", [])))
                for g in suggested if len(g.get("post_ids", [])) >= 2
            ]
        except Exception as e:  # noqa: BLE001 — clustering is never fatal
            log.warning("auto-cluster failed (fail-open to solo): %s", e)
            self.run_state.groups = []

    def confirm_group(self, title: str, member_ids: list[str]) -> None:
        """Record a confirmed roundup group, rendered as ONE carousel (cover +
        one slide per member). A new group that shares ANY member with an
        existing group replaces that whole prior group (a group is atomic)."""
        if not member_ids:
            return
        # Replace any existing group covering the same members.
        ids = set(member_ids)
        self.run_state.groups = [
            g for g in self.run_state.groups if not (set(g.member_ids) & ids)
        ]
        self.run_state.groups.append(GroupSpec(title=title, member_ids=list(member_ids)))

    # ---- Screen 2 -> queue + Screen 3 -----------------------------------
    def queue_and_setup(self, indices: list[int]) -> None:
        self.run_state.queue_from_candidates(indices)
        # Propagate group title to all queued candidates
        group_title = self.run_state.pending_group_title
        if group_title:
            for item in self.run_state.queue:
                item.candidate["_group_title"] = group_title
            self.run_state.pending_group_title = None
        self._setup_index = 0
        self._cancel_events = {}
        self._advance_setup()

    def _advance_setup(self) -> None:
        if self._setup_index >= len(self.run_state.queue):
            self._start_batch_run()
            return
        item = self.run_state.queue[self._setup_index]
        self.push_screen(SetupScreen(item, self._setup_index))

    def setup_confirmed(self, fmt: str, ratio: str, template_name: str, total_slides: int | None) -> None:
        item = self.run_state.queue[self._setup_index]
        item.format = fmt
        item.template = template_name
        # ratio + slide count travel on the candidate dict for produce()'s config.
        # Canonical key is "ratio" (NO underscore): engine.produce() reads
        # candidate.get("ratio"), so storing it under this exact key is what makes
        # the Screen-3 ratio choice actually reach the renderer (fixes the
        # "ratio silently dropped" handoff bug). "_total_slides" is consumed by
        # engine._write_config()'s carousel branch (Group D, Task D.6).
        item.candidate["ratio"] = ratio
        if total_slides is not None:
            item.candidate["_total_slides"] = total_slides
        self._setup_index += 1
        self.pop_screen()  # drop the SetupScreen we just confirmed
        self._advance_setup()

    def setup_skipped(self) -> None:
        item = self.run_state.queue[self._setup_index]
        item.stage = "cancelled"
        self._setup_index += 1
        self.pop_screen()
        self._advance_setup()

    def setup_back(self) -> None:
        """Go back to the Candidates screen to change selection.

        Pops the current SetupScreen (which was pushed over CandidatesScreen),
        clears the queue so the user can re-select, and lands on the still-loaded
        CandidatesScreen.
        """
        self.run_state.queue.clear()
        self._setup_index = 0
        self.pop_screen()

    # ---- Screen 4 -> sequential production ------------------------------
    def _start_batch_run(self) -> None:
        self.push_screen(DashboardScreen())
        self._produce_worker()

    def _produce_worker(self):
        app = self
        app.run_worker(app._run_batch_sync, thread=True, exclusive=True,
                       group="produce")

    def _run_batch_sync(self):
        app = self
        groups, solo = app.run_state.partition_queue()

        # --- roundups: one carousel per group ---
        for group, members in groups:
            cancel_event = threading.Event()
            # Key by every member's full-queue index so the Dashboard's cancel
            # (which passes a full-queue index) reaches this group's event.
            for m in members:
                app._cancel_events[app.run_state.queue.index(m)] = cancel_event
            lead = members[0]
            report = make_report(lead)
            try:
                for m in members:
                    app.engine.enrich(m.candidate, m.format or "carousel", report)
                    for w in m.candidate.get("warnings", []):
                        if w not in lead.warnings:
                            lead.warnings.append(w)
                ratio = lead.candidate.get("ratio") or "square"
                out_dir = lead.candidate.get("output_dir") or str(
                    app.engine._item_output_dir(lead.candidate))
                out = app.engine.produce_group(
                    title=group.title, members=[m.candidate for m in members],
                    out_dir=Path(out_dir), ratio=ratio, report=report,
                    cancel_event=cancel_event,
                )
                for m in members:
                    m.output_dir = str(out)
                    if m.stage != "done":
                        m.stage = "done"
            except app.engine.CancelledError:
                for m in members:
                    if m.stage != "cancelled":
                        m.stage = "cancelled"
                    m.warnings.append("cancelled by user")
            except Exception as exc:  # noqa: BLE001
                import traceback
                err_msg = str(exc) or type(exc).__name__
                report("error", err_msg)
                for m in members:
                    m.stage = "error"
                    m.warnings.append(f"error: {err_msg}")
                log.error("group produce failed for %s:\n%s",
                          group.title, traceback.format_exc())

        # --- solo items: one cover image each ---
        for item in solo:
            if item.stage == "cancelled" or item.template is None:
                continue
            cancel_event = threading.Event()
            app._cancel_events[app.run_state.queue.index(item)] = cancel_event
            report = make_report(item)
            try:
                app.engine.enrich(item.candidate, item.format, report)
                for w in item.candidate.get("warnings", []):
                    if w not in item.warnings:
                        item.warnings.append(w)
                template = app._resolve_template(item.template)
                out = app.engine.produce(
                    item, template, item.format, report,
                    cancel_event=cancel_event,
                )
                item.output_dir = str(out)
                if item.stage != "done":
                    item.stage = "done"
            except app.engine.CancelledError:
                if item.stage != "cancelled":
                    item.stage = "cancelled"
                item.warnings.append("cancelled by user")
            except Exception as exc:  # noqa: BLE001
                import traceback
                err_msg = str(exc) or type(exc).__name__
                report("error", err_msg)
                item.stage = "error"
                item.warnings.append(f"error: {err_msg}")
                log.error("produce failed for %s:\n%s",
                          item.candidate.get("title", "?"),
                          traceback.format_exc())

        app.call_from_thread(app._on_batch_done)

    def _resolve_template(self, name: str):
        # Use the registry cached once at startup (no per-item re-glob).
        for t in self.run_state.templates:
            if t.name == name:
                return t
        raise RuntimeError(f"template not found: {name}")

    def request_cancel(self, queue_index: int) -> None:
        """Dashboard 'c' action: set the active item's cancel Event so produce()
        terminates its orchestrator subprocess (D8). Does NOT kill the worker
        group — the produce loop catches CancelledError and advances to the
        next item."""
        event = self._cancel_events.get(queue_index)
        if event is not None:
            event.set()

    def _on_batch_done(self) -> None:
        self.push_screen(ResultsScreen())

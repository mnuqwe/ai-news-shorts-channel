"""Pilot smoke test: boot the app with a stubbed engine and assert the dashboard
item reaches 'done'. No real Playwright / Claude / subprocess (§7).

Prereq: Group A's 8 renderer/templates/*/template.yaml sidecars exist — the app
loads the real registry once and Screen 3 ranks it.
"""
from __future__ import annotations

import threading
import types
from pathlib import Path

import pytest

from scripts.tui.app import AutopilotApp

REPO_ROOT = Path(__file__).resolve().parents[1]
REAL_TEMPLATES = REPO_ROOT / "renderer" / "templates"


class _StubCancelledError(Exception):
    pass


def _stub_engine() -> types.SimpleNamespace:
    """A drop-in replacement for pipeline.engine: instant, deterministic stages."""

    def discover(sources, report):
        report("discover", "found 1 candidate", 1.0)
        return [{
            "id": "p1", "title": "Stub post", "url": "u1", "score": 42,
            "media_type": "image", "source_handle": "r/LocalLLaMA",
            "text_length": "short", "has_screenshot": True, "body": "b",
        }]

    def enrich(candidate, fmt, report):
        report("enrich", "enriched", 1.0)
        candidate["draft"] = {"headline": "H"}
        return candidate

    def produce(item_or_candidate, template, fmt, report, cancel_event=None):
        report("produce", "rendered", None)
        return Path("/tmp/out/p1")

    return types.SimpleNamespace(
        discover=discover,
        enrich=enrich,
        produce=produce,
        CancelledError=_StubCancelledError,
        TEMPLATES_DIR=REAL_TEMPLATES,
    )


@pytest.fixture(autouse=True)
def _offline_ranking(monkeypatch):
    """Force the deterministic offline ranker (no real `claude` CLI / API call),
    so Screen 3 ranking is instant and deterministic regardless of host setup."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr("scripts.pipeline.ranking.shutil.which", lambda _: None)


@pytest.fixture
def app():
    return AutopilotApp(engine=_stub_engine())


async def test_dashboard_reaches_done(app):
    from scripts.tui.screens.candidates import CandidatesScreen
    from scripts.tui.screens.dashboard import DashboardScreen
    from scripts.tui.screens.results import ResultsScreen
    from scripts.tui.screens.setup import SetupScreen

    async with app.run_test() as pilot:
        # Screen 1 -> click START button.
        # Note: enter is consumed by SelectionList (OptionList child) in Textual 8.2.7,
        # so we click the button directly instead.
        await pilot.click("#start-btn")
        await pilot.pause()
        # Discovery worker fills the candidate pool.
        for _ in range(20):
            if isinstance(app.screen, CandidatesScreen):
                break
            await pilot.pause(0.05)
        assert isinstance(app.screen, CandidatesScreen), (
            f"Expected CandidatesScreen, got {type(app.screen).__name__}"
        )
        for _ in range(20):
            if app.run_state.candidates:
                break
            await pilot.pause(0.05)
        assert app.run_state.candidates, "Discovery returned no candidates"
        # Screen 2 -> select the cursor row + queue.
        await pilot.press("space")
        await pilot.press("enter")
        await pilot.pause()
        # Screen 3 -> wait for ranking, confirm.
        for _ in range(20):
            if isinstance(app.screen, SetupScreen):
                break
            await pilot.pause(0.05)
        assert isinstance(app.screen, SetupScreen), (
            f"Expected SetupScreen, got {type(app.screen).__name__}"
        )
        setup = app.screen
        for _ in range(50):
            if setup._rankings:
                break
            await pilot.pause(0.05)
        assert setup._rankings, "Ranking returned empty list"
        await pilot.press("enter")
        await pilot.pause()
        # Screen 4 (DashboardScreen) may appear and disappear quickly if the stub engine
        # is instant. Wait for either DashboardScreen or ResultsScreen (both acceptable).
        for _ in range(50):
            if isinstance(app.screen, (DashboardScreen, ResultsScreen)):
                break
            await pilot.pause(0.05)
        # Wait for the item to complete regardless of which screen we're on.
        item = app.run_state.queue[0]
        for _ in range(100):
            if item.stage in ("done", "error"):
                break
            await pilot.pause(0.05)
        assert item.stage == "done", f"item stalled at stage={item.stage} msg={item.message}"
        assert item.output_dir == "/tmp/out/p1"

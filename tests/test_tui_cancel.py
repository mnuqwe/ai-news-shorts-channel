"""Tests for cancel integration and enrich-warning merge.

Issue 1 test: after a stub enrich that sets candidate["warnings"],
the produce-worker merges those warnings into ItemState.warnings so
the Results screen can surface them.

Issue 4 test: request_cancel(idx) sets the item's cancel Event.
Uses a direct unit-test of AutopilotApp.request_cancel (fallback
approach — the Pilot-driven variant proved unreliable due to the
stub worker finishing before the cancel key can be pressed in
bounded time).
"""
from __future__ import annotations

import threading
import types
from pathlib import Path

import pytest

from scripts.pipeline.state import ItemState
from scripts.tui.app import AutopilotApp


@pytest.fixture(autouse=True)
def _offline_ranking(monkeypatch):
    """Force the deterministic offline ranker (no real `claude` CLI / API call),
    so Screen 3 ranking is instant and deterministic regardless of host setup."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr("scripts.pipeline.ranking.shutil.which", lambda _: None)

REPO_ROOT = Path(__file__).resolve().parents[1]
REAL_TEMPLATES = REPO_ROOT / "renderer" / "templates"


class _StubCancelledError(Exception):
    pass


# ---------------------------------------------------------------------------
# Issue 1 — warnings merge: enrich -> ItemState
# ---------------------------------------------------------------------------

def _warning_merge_engine() -> types.SimpleNamespace:
    """Stub engine whose enrich() plants a warning on the candidate dict."""

    def discover(sources, report):
        report("discover", "found 1", 1.0)
        return [{
            "id": "w1", "title": "Warning post", "url": "u1", "score": 1,
            "media_type": "image", "source_handle": "r/test",
            "text_length": "short", "has_screenshot": True, "body": "",
        }]

    def enrich(candidate, fmt, report):
        # Simulate what the real engine does on video DL failure.
        candidate.setdefault("warnings", [])
        candidate["warnings"].append("video couldn't download — used screenshot")
        candidate["draft"] = {"headline": "H"}
        report("enrich", "enriched", 1.0)
        return candidate

    def produce(item_or_candidate, template, fmt, report, cancel_event=None):
        report("produce", "rendered", None)
        return Path("/tmp/out/w1")

    return types.SimpleNamespace(
        discover=discover,
        enrich=enrich,
        produce=produce,
        CancelledError=_StubCancelledError,
        TEMPLATES_DIR=REAL_TEMPLATES,
    )


@pytest.mark.asyncio
async def test_enrich_warnings_merged_into_item_state():
    """Enrich-produced warnings on candidate["warnings"] must propagate to
    ItemState.warnings so result_row() can display them."""
    from scripts.tui.screens.candidates import CandidatesScreen
    from scripts.tui.screens.results import ResultsScreen
    from scripts.tui.screens.setup import SetupScreen

    app = AutopilotApp(engine=_warning_merge_engine())
    async with app.run_test() as pilot:
        await pilot.click("#start-btn")
        await pilot.pause()

        for _ in range(20):
            if isinstance(app.screen, CandidatesScreen):
                break
            await pilot.pause(0.05)
        for _ in range(20):
            if app.run_state.candidates:
                break
            await pilot.pause(0.05)

        await pilot.press("space")
        await pilot.press("enter")
        await pilot.pause()

        for _ in range(20):
            if isinstance(app.screen, SetupScreen):
                break
            await pilot.pause(0.05)

        setup = app.screen
        for _ in range(50):
            if setup._rankings:
                break
            await pilot.pause(0.05)
        await pilot.press("enter")
        await pilot.pause()

        # Wait for the item to reach done or error.
        item = app.run_state.queue[0]
        for _ in range(100):
            if item.stage in ("done", "error"):
                break
            await pilot.pause(0.05)

        assert item.stage == "done", f"expected done, got {item.stage}"
        assert "video couldn't download — used screenshot" in item.warnings, (
            f"warning not merged into ItemState.warnings; got {item.warnings!r}"
        )


# ---------------------------------------------------------------------------
# Issue 4 — cancel: request_cancel sets the cancel Event
# (direct unit-test fallback — bounded, no hang risk)
# ---------------------------------------------------------------------------

def _blocking_engine() -> types.SimpleNamespace:
    """Stub engine whose produce() blocks until its cancel_event is set,
    then raises CancelledError — simulates a long render that honours cancel."""

    def discover(sources, report):
        report("discover", "found 1", 1.0)
        return [{
            "id": "c1", "title": "Cancel post", "url": "u2", "score": 1,
            "media_type": "image", "source_handle": "r/test",
            "text_length": "short", "has_screenshot": True, "body": "",
        }]

    def enrich(candidate, fmt, report):
        candidate["draft"] = {"headline": "H"}
        report("enrich", "enriched", 1.0)
        return candidate

    def produce(item_or_candidate, template, fmt, report, cancel_event=None):
        # Block until the cancel event fires, then raise CancelledError.
        if cancel_event is not None:
            cancel_event.wait(timeout=5)
            if cancel_event.is_set():
                raise _StubCancelledError("cancelled")
        return Path("/tmp/out/c1")

    return types.SimpleNamespace(
        discover=discover,
        enrich=enrich,
        produce=produce,
        CancelledError=_StubCancelledError,
        TEMPLATES_DIR=REAL_TEMPLATES,
    )


def test_request_cancel_sets_event():
    """request_cancel(idx) must set the cancel Event stored in _cancel_events[idx].

    This is a direct unit-test (fallback approach): we construct the app,
    manually seed _cancel_events[0] with a fresh Event, call request_cancel,
    and assert the event is set — without running the full Pilot flow.
    """
    app = AutopilotApp(engine=_blocking_engine())
    event = threading.Event()
    app._cancel_events[0] = event

    assert not event.is_set(), "precondition: event must start unset"
    app.request_cancel(0)
    assert event.is_set(), "request_cancel(0) must set _cancel_events[0]"


def test_request_cancel_missing_index_does_not_raise():
    """Calling request_cancel for an index that has no event must not raise."""
    app = AutopilotApp(engine=_blocking_engine())
    # Index 99 has no entry — should silently do nothing.
    app.request_cancel(99)  # must not raise

from __future__ import annotations

from scripts.pipeline.state import ItemState
from scripts.tui.screens.dashboard import glyph_for, timer_cell


def test_glyph_per_stage():
    assert glyph_for("queued") == "—"
    assert glyph_for("rank") == "▶"
    assert glyph_for("enrich") == "▶"
    assert glyph_for("produce") == "▶"
    assert glyph_for("done") == "✓"
    assert glyph_for("error") == "✗"
    assert glyph_for("cancelled") == "⊘"


def test_timer_cell_inactive_item_blank():
    # done / queued / error / cancelled are not "active" -> no live timer
    item = ItemState(candidate={}, stage="done", last_update=100.0)
    assert timer_cell(item, now=200.0) == ""


def test_timer_cell_active_normal_shows_message():
    item = ItemState(candidate={}, stage="enrich", message="drafting…", last_update=195.0)
    # idle = 5s -> normal -> spinner stand-in + message
    cell, kind = timer_cell(item, now=200.0, with_kind=True)
    assert kind == "normal"
    assert "drafting" in cell


def test_timer_cell_active_working_badge():
    item = ItemState(candidate={}, stage="produce", message="x", last_update=185.0)
    cell, kind = timer_cell(item, now=200.0, with_kind=True)  # idle 15s
    assert kind == "working"
    assert "working" in cell
    assert "15s" in cell


def test_timer_cell_active_stalled_badge():
    item = ItemState(candidate={}, stage="produce", message="x", last_update=160.0)
    cell, kind = timer_cell(item, now=200.0, with_kind=True)  # idle 40s
    assert kind == "stalled"
    assert "stalled" in cell
    assert "40s" in cell

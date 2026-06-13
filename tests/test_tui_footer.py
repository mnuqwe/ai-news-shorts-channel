from __future__ import annotations

from scripts.pipeline.state import ItemState
from scripts.tui.footer import footer_text


def test_footer_text_no_active_item():
    assert footer_text(None, now=100.0) == "— idle"


def test_footer_text_active_normal_shows_glyph_and_detail():
    item = ItemState(candidate={}, stage="enrich", message="drafting…", last_update=98.0)
    # idle 2s -> normal -> "▶ · drafting… · ⏱ 2s"
    out = footer_text(item, now=100.0)
    assert out.startswith("▶")
    assert "drafting…" in out
    assert "2s" in out


def test_footer_text_active_stalled_shows_warn():
    item = ItemState(candidate={}, stage="produce", message="x", last_update=50.0)
    out = footer_text(item, now=100.0)  # idle 50s
    assert "▶" in out
    assert "50s" in out


def test_footer_text_done_item_glyph():
    item = ItemState(candidate={}, stage="done", message="done", last_update=99.0)
    out = footer_text(item, now=100.0)
    assert out.startswith("✓")

from __future__ import annotations

from scripts.pipeline.state import ItemState
from scripts.tui.reporting import make_report


def test_make_report_updates_item_fields():
    item = ItemState(candidate={"title": "x"})
    clock = iter([100.0, 101.0])
    report = make_report(item, clock=lambda: next(clock))

    report("enrich", "drafting copy…", 0.4)
    assert item.stage == "enrich"
    assert item.message == "drafting copy…"
    assert item.pct == 0.4
    assert item.last_update == 100.0

    report("produce", "ffmpeg line", None)
    assert item.stage == "produce"
    assert item.message == "ffmpeg line"
    assert item.pct is None
    assert item.last_update == 101.0


def test_make_report_default_pct_is_none():
    item = ItemState(candidate={})
    report = make_report(item, clock=lambda: 5.0)
    report("rank", "scoring…")
    assert item.pct is None
    assert item.last_update == 5.0


def test_make_report_returns_none():
    item = ItemState(candidate={})
    report = make_report(item, clock=lambda: 0.0)
    assert report("done", "ok", 1.0) is None

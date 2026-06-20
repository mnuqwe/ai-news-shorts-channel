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


def test_batch_runner_calls_produce_group_for_groups(monkeypatch, tmp_path):
    from scripts.tui.app import AutopilotApp
    from scripts.tui.run_state import GroupSpec

    app = AutopilotApp()
    app.run_state.candidates = [
        {"id": x, "title": x, "url": f"https://x/{x}"} for x in ("a", "b", "c")
    ]
    app.run_state.queue_from_candidates([0, 1, 2])
    for it in app.run_state.queue:
        it.format = "carousel"; it.template = "carousel-static"
    app.run_state.groups = [GroupSpec(title="Pair", member_ids=["a", "b"])]

    calls = {"group": 0, "solo": 0}
    monkeypatch.setattr(app.engine, "enrich", lambda *a, **k: None)
    monkeypatch.setattr(app.engine, "produce_group",
                        lambda **k: (calls.__setitem__("group", calls["group"] + 1)
                                     or tmp_path))
    monkeypatch.setattr(app.engine, "produce",
                        lambda *a, **k: (calls.__setitem__("solo", calls["solo"] + 1)
                                         or tmp_path))
    # Isolate the partition->route logic: _on_batch_done pushes a screen (needs a
    # running app) and call_from_thread needs a live event loop, so stub both.
    # The template registry isn't loaded (no on_mount), so stub _resolve_template
    # too — otherwise the solo item's produce() call is swallowed by the error path.
    monkeypatch.setattr(app, "_on_batch_done", lambda: None)
    monkeypatch.setattr(app, "call_from_thread", lambda fn, *a: fn(*a))
    monkeypatch.setattr(app, "_resolve_template", lambda name: object())

    app._run_batch_sync()   # synchronous core extracted from _produce_worker
    assert calls["group"] == 1   # one roundup for {a,b}
    assert calls["solo"] == 1    # c rendered solo


def test_cancel_event_keyed_by_full_queue_index(monkeypatch, tmp_path):
    # queue [a,b,c], group {a,b}; solo c is full-queue index 2.
    # Cancelling index 2 must fire c's event (not be a no-op / wrong item).
    from scripts.tui.app import AutopilotApp
    from scripts.tui.run_state import GroupSpec
    app = AutopilotApp()
    app.run_state.candidates = [
        {"id": x, "title": x, "url": f"https://x/{x}"} for x in ("a", "b", "c")
    ]
    app.run_state.queue_from_candidates([0, 1, 2])
    for it in app.run_state.queue:
        it.format = "carousel"; it.template = "carousel-static"
    app.run_state.groups = [GroupSpec(title="Pair", member_ids=["a", "b"])]

    captured = {}
    # capture the cancel_event each engine fn receives, then return immediately
    monkeypatch.setattr(app.engine, "enrich", lambda *a, **k: None)
    monkeypatch.setattr(app, "_resolve_template", lambda n: object())

    def fake_produce(item, template, fmt, report, cancel_event=None):
        captured["solo_event"] = cancel_event
        return tmp_path

    def fake_produce_group(**k):
        captured["group_event"] = k.get("cancel_event")
        return tmp_path

    monkeypatch.setattr(app.engine, "produce", fake_produce)
    monkeypatch.setattr(app.engine, "produce_group", fake_produce_group)
    monkeypatch.setattr(app, "_on_batch_done", lambda: None)
    monkeypatch.setattr(app, "call_from_thread", lambda fn, *a: fn(*a))

    app._run_batch_sync()
    # solo item c is full-queue index 2; its event must be registered under key 2
    assert app._cancel_events.get(2) is captured["solo_event"]
    # both grouped members (indices 0 and 1) share the group's event
    assert app._cancel_events.get(0) is captured["group_event"]
    assert app._cancel_events.get(1) is captured["group_event"]

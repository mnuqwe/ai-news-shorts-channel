from __future__ import annotations

import types
from pathlib import Path

import pytest
from rich.text import Text
from textual.widgets import DataTable

from scripts.tui.app import AutopilotApp
from scripts.tui.screens.candidates import candidate_row

_REAL_TEMPLATES = Path(__file__).resolve().parents[1] / "renderer" / "templates"


def test_candidate_row_full():
    c = {
        "score": 1234,
        "media_type": "video",
        "source_handle": "r/LocalLLaMA",
        "title": "A new open model drops",
    }
    sel, score, mtype, elig, source, title = candidate_row(c, selected=True)
    assert sel == "[x]"
    assert score == "1234"
    assert mtype == "video"
    assert source == "r/LocalLLaMA"
    assert title == "A new open model drops"


def test_candidate_row_defaults_and_unselected():
    sel, score, mtype, elig, source, title = candidate_row({}, selected=False)
    assert sel == "[ ]"
    assert score == "0"
    assert mtype == "none"
    assert elig == ""
    assert source == ""
    assert title == "(untitled)"


def test_candidate_row_truncates_long_title():
    c = {"title": "x" * 100}
    _sel, _score, _mtype, _elig, _source, title = candidate_row(c, selected=False)
    assert len(title) <= 60
    assert title.endswith("…")


def _cell_text(value) -> str:
    return value.plain if isinstance(value, Text) else str(value)


def _stub_engine():
    def discover(sources, report):
        return [
            # title carries a Reddit "[D]" tag — must survive markup parsing too.
            {"id": "p1", "title": "[D] Why transformers win", "url": "u1",
             "score": 42, "media_type": "image", "source_handle": "r/ML",
             "text_length": "short", "has_screenshot": True, "body": "b"},
        ]
    return types.SimpleNamespace(
        discover=discover, enrich=lambda *a: a[0],
        produce=lambda *a, **k: Path("/tmp/x"),
        CancelledError=type("E", (Exception,), {}), TEMPLATES_DIR=_REAL_TEMPLATES,
    )


def test_accepting_group_records_groupspec(monkeypatch):
    from scripts.tui.app import AutopilotApp
    from scripts.tui.run_state import GroupSpec

    app = AutopilotApp()
    app.run_state.candidates = [
        {"id": "a", "title": "A"}, {"id": "b", "title": "B"}, {"id": "c", "title": "C"},
    ]
    # Simulate a confirmed group of a+b titled "Pair"
    app.confirm_group("Pair", ["a", "b"])
    assert any(isinstance(g, GroupSpec) and g.member_ids == ["a", "b"]
               and g.title == "Pair" for g in app.run_state.groups)


def test_confirm_group_overlap_replaces_prior(monkeypatch):
    from scripts.tui.app import AutopilotApp
    from scripts.tui.run_state import GroupSpec
    app = AutopilotApp()
    app.confirm_group("First", ["a", "b"])
    app.confirm_group("Second", ["b", "c"])   # shares 'b' -> replaces First
    titles = [g.title for g in app.run_state.groups]
    assert titles == ["Second"]
    assert app.run_state.groups[0].member_ids == ["b", "c"]


def test_confirm_group_ignores_empty_members():
    from scripts.tui.app import AutopilotApp
    app = AutopilotApp()
    app.confirm_group("Empty", [])
    assert app.run_state.groups == []


@pytest.mark.asyncio
async def test_selecting_a_row_shows_checkbox_not_blank():
    """Regression: the '[x]' checkbox is Rich markup ('[x]' parses to empty),
    so selecting a row used to make the cell disappear. Cells are wrapped in
    rich.Text now; assert the rendered cell flips '[ ]' -> '[x]' and the Reddit
    '[D]' title survives."""
    from scripts.tui.screens.candidates import CandidatesScreen

    app = AutopilotApp(engine=_stub_engine())
    async with app.run_test() as pilot:
        await pilot.pause(0.3)
        app.screen._start()
        for _ in range(40):
            if isinstance(app.screen, CandidatesScreen) and app.run_state.candidates:
                break
            await pilot.pause(0.1)
        scr = app.screen
        table = scr.query_one("#cand-table", DataTable)
        cols = list(table.columns)
        key0 = scr._row_keys[0]

        assert _cell_text(table.get_cell(key0, cols[0])) == "[ ]"
        await pilot.press("space")
        await pilot.pause()
        assert _cell_text(table.get_cell(key0, cols[0])) == "[x]"
        # Reddit tag in title preserved (not eaten as markup)
        assert _cell_text(table.get_cell(key0, cols[5])) == "[D] Why transformers win"


def test_auto_cluster_records_suggested_groups(monkeypatch):
    from scripts.tui.app import AutopilotApp
    from scripts.tui.run_state import GroupSpec
    from scripts.pipeline import grouping

    monkeypatch.setattr(grouping, "suggest_groups",
        lambda cands, **k: [{"theme": "models", "title": "3 New Models",
                             "post_ids": ["a", "b", "c"]}])
    app = AutopilotApp()
    cands = [{"id": x, "title": x} for x in ("a", "b", "c", "d")]
    app.auto_cluster(cands)
    assert any(isinstance(g, GroupSpec) and g.title == "3 New Models"
               and g.member_ids == ["a", "b", "c"] for g in app.run_state.groups)


def test_auto_cluster_failopen(monkeypatch):
    from scripts.tui.app import AutopilotApp
    from scripts.pipeline import grouping
    def boom(*a, **k): raise RuntimeError("no api key")
    monkeypatch.setattr(grouping, "suggest_groups", boom)
    app = AutopilotApp()
    app.auto_cluster([{"id": "a", "title": "a"}])
    assert app.run_state.groups == []   # failed cleanly, no groups

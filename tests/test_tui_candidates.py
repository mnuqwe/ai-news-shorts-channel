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


@pytest.mark.asyncio
async def test_selecting_a_row_shows_checkbox_not_blank():
    """Regression: the '[x]' checkbox is Rich markup ('[x]' parses to empty),
    so selecting a row used to make the cell disappear. Cells are wrapped in
    rich.Text now; assert the rendered cell flips '[ ]' -> '[x]' and the Reddit
    '[D]' title survives."""
    from scripts.tui.screens.candidates import CandidatesScreen

    app = AutopilotApp(engine=_stub_engine())
    async with app.run_test() as pilot:
        await pilot.click("#start-btn")
        await pilot.pause()
        for _ in range(20):
            if isinstance(app.screen, CandidatesScreen) and app.run_state.candidates:
                break
            await pilot.pause(0.05)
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

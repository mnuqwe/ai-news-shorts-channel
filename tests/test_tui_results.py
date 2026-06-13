from __future__ import annotations

from scripts.pipeline.state import ItemState
from scripts.tui.screens.results import result_row


def test_result_row_done_with_output():
    item = ItemState(
        candidate={"title": "Post A"},
        stage="done",
        output_dir="/out/autopilot/a",
    )
    status, title, out, warn = result_row(item)
    assert status == "✓ done"
    assert title == "Post A"
    assert out == "/out/autopilot/a"
    assert warn == ""


def test_result_row_error_no_output():
    item = ItemState(candidate={"title": "Post B"}, stage="error")
    status, title, out, warn = result_row(item)
    assert status == "✗ error"
    assert out == "—"


def test_result_row_warnings_joined():
    item = ItemState(
        candidate={"title": "C"},
        stage="done",
        output_dir="/o",
        warnings=["video couldn't download — used screenshot", "x"],
    )
    _status, _title, _out, warn = result_row(item)
    assert "video couldn't download" in warn
    assert "; " in warn

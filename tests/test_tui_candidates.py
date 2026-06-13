from __future__ import annotations

from scripts.tui.screens.candidates import candidate_row


def test_candidate_row_full():
    c = {
        "score": 1234,
        "media_type": "video",
        "source_handle": "r/LocalLLaMA",
        "title": "A new open model drops",
    }
    sel, score, mtype, source, title = candidate_row(c, selected=True)
    assert sel == "[x]"
    assert score == "1234"
    assert mtype == "video"
    assert source == "r/LocalLLaMA"
    assert title == "A new open model drops"


def test_candidate_row_defaults_and_unselected():
    sel, score, mtype, source, title = candidate_row({}, selected=False)
    assert sel == "[ ]"
    assert score == "0"
    assert mtype == "none"
    assert source == ""
    assert title == "(untitled)"


def test_candidate_row_truncates_long_title():
    c = {"title": "x" * 100}
    _sel, _score, _mtype, _source, title = candidate_row(c, selected=False)
    assert len(title) <= 60
    assert title.endswith("…")

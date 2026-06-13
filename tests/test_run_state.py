from __future__ import annotations

from scripts.pipeline.state import ItemState
from scripts.tui.run_state import RunState


def test_runstate_defaults_empty():
    rs = RunState()
    assert rs.sources == {"reddit_subs": [], "rss_feeds": False, "pasted_url": None}
    assert rs.candidates == []
    assert rs.queue == []
    assert rs.templates == []


def test_queue_from_candidates_builds_itemstates():
    rs = RunState()
    c1 = {"id": "a", "title": "Post A", "url": "u1", "score": 9}
    c2 = {"id": "b", "title": "Post B", "url": "u2", "score": 4}
    rs.candidates = [c1, c2]
    rs.queue_from_candidates([0, 1])
    assert len(rs.queue) == 2
    assert all(isinstance(it, ItemState) for it in rs.queue)
    assert rs.queue[0].candidate is c1
    assert rs.queue[0].stage == "queued"


def test_queue_from_candidates_ignores_out_of_range():
    rs = RunState()
    rs.candidates = [{"id": "a", "title": "A", "url": "u"}]
    rs.queue_from_candidates([0, 5, -1])
    assert len(rs.queue) == 1

from __future__ import annotations

from scripts.pipeline.state import ItemState
from scripts.tui.run_state import GroupSpec, RunState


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


def _rs_with_queue(ids):
    rs = RunState()
    rs.candidates = [{"id": i, "title": i, "url": f"https://x/{i}"} for i in ids]
    rs.queue_from_candidates(list(range(len(ids))))
    return rs


def test_groupspec_holds_title_and_members():
    g = GroupSpec(title="Top 3 AI News", member_ids=["a", "b", "c"])
    assert g.title == "Top 3 AI News"
    assert g.member_ids == ["a", "b", "c"]


def test_partition_queue_groups_vs_solo():
    rs = _rs_with_queue(["a", "b", "c", "d"])
    rs.groups = [GroupSpec(title="Pair", member_ids=["a", "c"])]
    groups, solo = rs.partition_queue()
    assert len(groups) == 1
    g, members = groups[0]
    assert g.title == "Pair"
    assert [m.candidate["id"] for m in members] == ["a", "c"]
    assert [m.candidate["id"] for m in solo] == ["b", "d"]


def test_partition_queue_no_groups_all_solo():
    rs = _rs_with_queue(["a", "b"])
    groups, solo = rs.partition_queue()
    assert groups == []
    assert [m.candidate["id"] for m in solo] == ["a", "b"]


def test_partition_queue_single_member_group_degrades_to_solo():
    rs = _rs_with_queue(["a", "b", "c"])
    # group lists 2 ids but only one ("a") is actually in the queue -> degrade
    rs.groups = [GroupSpec(title="Lonely", member_ids=["a", "zzz"])]
    groups, solo = rs.partition_queue()
    assert groups == []
    assert [m.candidate["id"] for m in solo] == ["a", "b", "c"]

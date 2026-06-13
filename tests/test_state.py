from __future__ import annotations

import pytest

from scripts.pipeline.state import (
    STALL_SECONDS,
    WORKING_SECONDS,
    stall_badge,
)


def test_thresholds_are_the_documented_constants():
    assert WORKING_SECONDS == 10.0
    assert STALL_SECONDS == 30.0


def test_normal_below_working_threshold():
    kind, text = stall_badge(0.0)
    assert kind == "normal"
    assert text == ""


def test_working_boundary_is_strict_greater_than():
    # idle == 10.0 is still "normal" (boundary is strict >).
    assert stall_badge(10.0) == ("normal", "")


def test_just_over_working_threshold_is_amber():
    kind, text = stall_badge(10.5)
    assert kind == "working"
    assert text == "…working 10s"  # floored to int


def test_working_in_the_middle_band():
    kind, text = stall_badge(15.9)
    assert kind == "working"
    assert text == "…working 15s"  # floored to int


def test_stall_boundary_is_strict_greater_than():
    # idle == 30.0 is still "working", NOT "stalled".
    kind, text = stall_badge(30.0)
    assert kind == "working"
    assert text == "…working 30s"


def test_just_over_stall_threshold_is_red():
    kind, text = stall_badge(30.5)
    assert kind == "stalled"
    assert text == "⚠ stalled? 30s"  # floored to int


def test_deep_stall():
    kind, text = stall_badge(120.0)
    assert kind == "stalled"
    assert text == "⚠ stalled? 120s"


@pytest.mark.parametrize(
    "idle,expected_kind",
    [
        (0.0, "normal"),
        (9.99, "normal"),
        (10.0, "normal"),
        (10.01, "working"),
        (29.99, "working"),
        (30.0, "working"),
        (30.01, "stalled"),
        (999.0, "stalled"),
    ],
)
def test_badge_kind_bands(idle, expected_kind):
    assert stall_badge(idle)[0] == expected_kind


from scripts.pipeline.state import (  # noqa: E402
    STAGES,
    ItemState,
    bucket_text_length,
)


def test_stages_tuple_exact_order():
    assert STAGES == (
        "queued",
        "rank",
        "enrich",
        "produce",
        "done",
        "error",
        "cancelled",
    )


def test_itemstate_minimal_construction_defaults():
    c = {"id": "abc", "title": "Hello"}
    item = ItemState(candidate=c)
    assert item.candidate is c
    assert item.format is None
    assert item.template is None
    assert item.stage == "queued"
    assert item.message == ""
    assert item.pct is None
    assert item.last_update == 0.0
    assert item.output_dir is None
    assert item.warnings == []


def test_itemstate_warnings_are_independent_lists():
    a = ItemState(candidate={})
    b = ItemState(candidate={})
    a.warnings.append("video couldn't download — used screenshot")
    assert a.warnings == ["video couldn't download — used screenshot"]
    assert b.warnings == []  # not shared via mutable default


def test_itemstate_accepts_full_fields():
    item = ItemState(
        candidate={"id": "x"},
        format="carousel",
        template="carousel-cover",
        stage="produce",
        message="rendering…",
        pct=0.5,
        last_update=123.4,
        output_dir="/tmp/out",
        warnings=["w"],
    )
    assert item.format == "carousel"
    assert item.template == "carousel-cover"
    assert item.stage == "produce"
    assert item.pct == 0.5
    assert item.output_dir == "/tmp/out"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("", "short"),
        (None, "short"),
        ("a" * 279, "short"),
        ("a" * 280, "medium"),
        ("a" * 1199, "medium"),
        ("a" * 1200, "long"),
        ("a" * 5000, "long"),
    ],
)
def test_bucket_text_length(text, expected):
    assert bucket_text_length(text) == expected

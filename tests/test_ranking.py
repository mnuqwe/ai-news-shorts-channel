# tests/test_ranking.py
from __future__ import annotations

from pathlib import Path

import pytest

from scripts.pipeline.ranking import hard_filter
from scripts.pipeline.registry import Template, TemplateFits, TemplateInputs


def _tpl(
    name: str,
    kind: str,
    *,
    needs_media: bool = False,
    ratios: list[str] | None = None,
    media: list[str] | None = None,
    text_length: list[str] | None = None,
) -> Template:
    return Template(
        name=name,
        kind=kind,
        orchestrator="make_carousel.py" if kind == "carousel" else "make_video.py",
        ratios=list(ratios or []),
        fits=TemplateFits(
            media=list(media or ["image", "video", "none"]),
            text_length=list(text_length or ["short", "medium", "long"]),
            best_for="",
        ),
        inputs=TemplateInputs(needs_media=needs_media, needs_tts=False, multi_slide=False),
        path=Path("renderer/templates") / name,
        carousel_kind=("cover" if kind == "carousel" else None),
    )


def _candidate(**over) -> dict:
    base = {
        "id": "x1",
        "title": "Some post",
        "body": "body text",
        "media_type": "image",
        "media_url": "https://example.com/a.png",
        "has_screenshot": False,
        "text_length": "short",
        "score": 10,
        "num_comments": 2,
    }
    base.update(over)
    return base


def test_hard_filter_drops_wrong_kind():
    video = _tpl("diy-style", "video")
    carousel = _tpl("carousel-cover", "carousel")
    eligible, rejected = hard_filter(_candidate(), [video, carousel], "carousel")
    assert [t.name for t in eligible] == ["carousel-cover"]
    assert len(rejected) == 1
    rej_tpl, reason = rejected[0]
    assert rej_tpl.name == "diy-style"
    assert reason == "needs video, you chose carousel"


def test_hard_filter_drops_needs_media_when_post_has_none():
    needs = _tpl("carousel-slide", "carousel", needs_media=True)
    cand = _candidate(media_type="none", media_url=None, has_screenshot=False)
    eligible, rejected = hard_filter(cand, [needs], "carousel")
    assert eligible == []
    assert rejected[0][1] == "needs media; post has none"


def test_hard_filter_needs_media_satisfied_by_screenshot():
    needs = _tpl("carousel-screenshot", "carousel", needs_media=True)
    cand = _candidate(media_type="none", media_url=None, has_screenshot=True)
    eligible, rejected = hard_filter(cand, [needs], "carousel")
    assert [t.name for t in eligible] == ["carousel-screenshot"]
    assert rejected == []


def test_hard_filter_ratio_mismatch():
    vertical_only = _tpl("diy-style", "video", ratios=["vertical"])
    eligible, rejected = hard_filter(_candidate(), [vertical_only], "video", ratio="square")
    assert eligible == []
    assert rejected[0][1] == "ratio square unsupported"


def test_hard_filter_ratio_ok_and_no_ratio_declared():
    any_ratio = _tpl("carousel-cover", "carousel", ratios=[])
    declared = _tpl("carousel-slide", "carousel", ratios=["square", "vertical"])
    eligible, rejected = hard_filter(
        _candidate(), [any_ratio, declared], "carousel", ratio="square"
    )
    assert [t.name for t in eligible] == ["carousel-cover", "carousel-slide"]
    assert rejected == []

# tests/test_ranking.py
from __future__ import annotations

from pathlib import Path

from scripts.pipeline.ranking import (
    RANK_TEMPLATES_TOOL,
    _build_rank_prompt,
    _fallback_scores,
    hard_filter,
    rank_templates,
)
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


def test_fallback_full_match_scores_5():
    t = _tpl(
        "carousel-cover",
        "carousel",
        media=["image", "video"],
        text_length=["short", "medium"],
    )
    cand = _candidate(media_type="image", text_length="short")
    out = _fallback_scores(cand, [t], "carousel")
    assert out == [
        {
            "template": "carousel-cover",
            "score": 5.0,
            "reason": "rule-of-thumb: media=hit, text=hit",
        }
    ]


def test_fallback_media_miss_text_hit_scores_3():
    t = _tpl(
        "carousel-cover",
        "carousel",
        media=["video"],
        text_length=["short"],
    )
    cand = _candidate(media_type="image", text_length="short")
    out = _fallback_scores(cand, [t], "carousel")
    assert out[0]["score"] == 3.0
    assert out[0]["reason"] == "rule-of-thumb: media=miss, text=hit"


def test_fallback_both_miss_scores_1():
    # candidate: media_type="image", text_length="short"
    # template:  media=["video"] (image -> miss), text_length=["long"] (short -> miss)
    # => media miss + text miss + baseline 1.0 = 1.0
    t = _tpl(
        "carousel-cover",
        "carousel",
        media=["video"],
        text_length=["long"],
    )
    cand = _candidate(media_type="image", text_length="short")
    out = _fallback_scores(cand, [t], "carousel")
    assert out[0]["score"] == 1.0
    assert out[0]["reason"] == "rule-of-thumb: media=miss, text=miss"


def test_fallback_sorted_descending_stable_on_ties():
    # a (full match -> 5), b (text only -> 3), c (full match -> 5, registry-after a)
    a = _tpl("a", "carousel", media=["image"], text_length=["short"])
    b = _tpl("b", "carousel", media=["video"], text_length=["short"])
    c = _tpl("c", "carousel", media=["image"], text_length=["short"])
    cand = _candidate(media_type="image", text_length="short")
    out = _fallback_scores(cand, [a, b, c], "carousel")
    assert [r["template"] for r in out] == ["a", "c", "b"]
    assert [r["score"] for r in out] == [5.0, 5.0, 3.0]


def test_rank_tool_schema_shape():
    assert RANK_TEMPLATES_TOOL["name"] == "rank_templates"
    schema = RANK_TEMPLATES_TOOL["input_schema"]
    assert schema["required"] == ["rankings"]
    item = schema["properties"]["rankings"]["items"]
    assert item["required"] == ["template", "score", "reason"]
    score = item["properties"]["score"]
    assert score["type"] == "number"
    assert score["minimum"] == 0
    assert score["maximum"] == 5


def test_build_rank_prompt_lists_templates_and_signals():
    a = _tpl("carousel-cover", "carousel", media=["image"], text_length=["short"])
    b = _tpl("carousel-slide", "carousel", media=["video"], text_length=["medium"])
    cand = _candidate(
        title="Big model drop",
        media_type="image",
        text_length="short",
        has_screenshot=True,
        score=321,
        num_comments=44,
        source_handle="r/LocalLLaMA",
    )
    prompt = _build_rank_prompt(cand, [a, b], "carousel")
    # every eligible template name appears
    assert "carousel-cover" in prompt
    assert "carousel-slide" in prompt
    # the chosen format and the post's signals are present
    assert "carousel" in prompt
    assert "Big model drop" in prompt
    assert "image" in prompt
    assert "short" in prompt
    assert "r/LocalLLaMA" in prompt
    assert "321" in prompt


class _Recorder:
    """Stand-in for the Report callback; records (stage, message, pct) tuples."""

    def __init__(self):
        self.calls: list[tuple[str, str, float | None]] = []

    def __call__(self, stage: str, message: str, pct: float | None = None) -> None:
        self.calls.append((stage, message, pct))


def test_rank_templates_uses_fallback_without_api_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    # No `claude` CLI either -> the deterministic offline fallback.
    monkeypatch.setattr("scripts.pipeline.ranking.shutil.which", lambda _: None)
    a = _tpl("carousel-cover", "carousel", media=["image"], text_length=["short"])
    b = _tpl("carousel-slide", "carousel", media=["video"], text_length=["long"])
    cand = _candidate(media_type="image", text_length="short")
    rep = _Recorder()

    out = rank_templates(cand, [a, b], "carousel", rep)

    # identical to the deterministic fallback
    assert out == _fallback_scores(cand, [a, b], "carousel")
    # top is the full-match carousel-cover at 5.0
    assert out[0]["template"] == "carousel-cover"
    assert out[0]["score"] == 5.0


def test_rank_templates_emits_report_stages(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr("scripts.pipeline.ranking.shutil.which", lambda _: None)
    a = _tpl("carousel-cover", "carousel", media=["image"], text_length=["short"])
    cand = _candidate(media_type="image", text_length="short")
    rep = _Recorder()

    rank_templates(cand, [a], "carousel", rep)

    assert rep.calls[0] == ("rank", "scoring 1 templates…", None)
    assert rep.calls[-1] == ("rank", "ranked: carousel-cover (5.0)", 1.0)


class _FakeProc:
    def __init__(self, stdout="", stderr="", returncode=0):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


def test_rank_templates_uses_claude_cli_when_no_api_key(monkeypatch):
    # No API key, but `claude` IS on PATH -> use the CLI subprocess path.
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr("scripts.pipeline.ranking.shutil.which", lambda _: "/usr/bin/claude")

    a = _tpl("carousel-cover", "carousel", media=["image"], text_length=["short"])
    b = _tpl("carousel-slide", "carousel", media=["video"], text_length=["long"])
    cand = _candidate(media_type="image", text_length="short")

    captured = {}

    def fake_run(cmd, capture_output, text, check):
        captured["cmd"] = cmd
        # CLI returns a bare JSON array (with a stray markdown fence to prove we strip it).
        payload = (
            '```json\n'
            '[{"template": "carousel-slide", "score": 4.5, "reason": "cli pick"},'
            ' {"template": "carousel-cover", "score": 2.0, "reason": "meh"},'
            ' {"template": "ghost", "score": 9, "reason": "not eligible"}]\n'
            '```'
        )
        return _FakeProc(stdout=payload, returncode=0)

    monkeypatch.setattr("scripts.pipeline.ranking.subprocess.run", fake_run)
    rep = _Recorder()

    out = rank_templates(cand, [a, b], "carousel", rep)

    # invoked `claude -p`
    assert captured["cmd"][0] == "claude" and captured["cmd"][1] == "-p"
    # ghost (not eligible) dropped; sorted DESC by score
    assert [r["template"] for r in out] == ["carousel-slide", "carousel-cover"]
    assert out[0]["score"] == 4.5 and out[0]["reason"] == "cli pick"
    assert rep.calls[-1] == ("rank", "ranked: carousel-slide (4.5)", 1.0)


def test_rank_templates_cli_error_degrades_to_fallback(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr("scripts.pipeline.ranking.shutil.which", lambda _: "/usr/bin/claude")
    monkeypatch.setattr(
        "scripts.pipeline.ranking.subprocess.run",
        lambda *a, **k: _FakeProc(stdout="not json", stderr="boom", returncode=1),
    )
    a = _tpl("carousel-cover", "carousel", media=["image"], text_length=["short"])
    cand = _candidate(media_type="image", text_length="short")
    rep = _Recorder()

    out = rank_templates(cand, [a], "carousel", rep)

    # graceful: identical to the deterministic fallback despite `claude` being present
    assert out == _fallback_scores(cand, [a], "carousel")


class _FakeBlock:
    def __init__(self, type_: str, input_: dict | None = None):
        self.type = type_
        self.input = input_ or {}


class _FakeResp:
    def __init__(self, blocks):
        self.content = blocks


class _FakeMessages:
    def __init__(self, resp=None, exc=None):
        self._resp = resp
        self._exc = exc
        self.create_kwargs = None

    def create(self, **kwargs):
        self.create_kwargs = kwargs
        if self._exc is not None:
            raise self._exc
        return self._resp


class _FakeAnthropic:
    """Captures construction + returns a canned messages object."""

    last_instance = None

    def __init__(self, *, resp=None, exc=None):
        self.messages = _FakeMessages(resp=resp, exc=exc)

    @classmethod
    def factory(cls, *, resp=None, exc=None):
        def _make(api_key):  # signature matches Anthropic(api_key=...)
            inst = cls(resp=resp, exc=exc)
            cls.last_instance = inst
            return inst
        return _make


def test_rank_templates_api_path_returns_model_rankings(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-key")
    a = _tpl("carousel-cover", "carousel")
    b = _tpl("carousel-slide", "carousel")

    tool_block = _FakeBlock(
        "tool_use",
        {
            "rankings": [
                {"template": "carousel-slide", "score": 4.0, "reason": "swipeable"},
                {"template": "carousel-cover", "score": 2.0, "reason": "ok hero"},
                {"template": "ghost-template", "score": 5.0, "reason": "not eligible"},
            ]
        },
    )
    resp = _FakeResp([_FakeBlock("text"), tool_block])

    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", _FakeAnthropic.factory(resp=resp))

    cand = _candidate()
    rep = _Recorder()
    out = rank_templates(cand, [a, b], "carousel", rep)

    # unknown "ghost-template" dropped; sorted DESCENDING by score
    assert [r["template"] for r in out] == ["carousel-slide", "carousel-cover"]
    assert out[0]["score"] == 4.0
    assert out[0]["reason"] == "swipeable"
    # the forced-tool call shape was used
    kwargs = _FakeAnthropic.last_instance.messages.create_kwargs
    assert kwargs["model"] == "claude-sonnet-4-5"
    assert kwargs["tool_choice"] == {"type": "tool", "name": "rank_templates"}
    # final report reflects the model's top pick
    assert rep.calls[-1] == ("rank", "ranked: carousel-slide (4.0)", 1.0)


def test_rank_templates_api_error_degrades_to_fallback(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-key")
    # No `claude` CLI either, so an API error cascades straight to the
    # deterministic fallback (not to the CLI path).
    monkeypatch.setattr("scripts.pipeline.ranking.shutil.which", lambda _: None)
    a = _tpl("carousel-cover", "carousel", media=["image"], text_length=["short"])
    cand = _candidate(media_type="image", text_length="short")

    import anthropic
    monkeypatch.setattr(
        anthropic,
        "Anthropic",
        _FakeAnthropic.factory(exc=RuntimeError("boom")),
    )

    rep = _Recorder()
    out = rank_templates(cand, [a], "carousel", rep)

    # graceful: identical to the deterministic fallback despite the key being set
    assert out == _fallback_scores(cand, [a], "carousel")
    assert out[0]["score"] == 5.0


def test_filter_then_rank_pipeline_offline(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr("scripts.pipeline.ranking.shutil.which", lambda _: None)
    # a video template (wrong kind), a media-needing carousel (post has media),
    # and a media-needing carousel for a media-less post variant.
    video = _tpl("diy-style", "video")
    cover = _tpl("carousel-cover", "carousel", media=["image"], text_length=["short"])
    slide = _tpl(
        "carousel-slide",
        "carousel",
        needs_media=True,
        media=["image"],
        text_length=["short"],
    )
    cand = _candidate(media_type="image", text_length="short", has_screenshot=False)

    eligible, rejected = hard_filter(cand, [video, cover, slide], "carousel")
    assert [t.name for t in eligible] == ["carousel-cover", "carousel-slide"]
    assert [t.name for t, _ in rejected] == ["diy-style"]

    rep = _Recorder()
    ranked = rank_templates(cand, eligible, "carousel", rep)

    ranked_names = {r["template"] for r in ranked}
    # the rejected video template is never ranked
    assert "diy-style" not in ranked_names
    assert ranked_names == {"carousel-cover", "carousel-slide"}
    # both full matches score 5.0; registry order breaks the tie
    assert [r["template"] for r in ranked] == ["carousel-cover", "carousel-slide"]
    assert all(r["score"] == 5.0 for r in ranked)

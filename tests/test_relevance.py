# tests/test_relevance.py
from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from scripts.pipeline import relevance


class _Recorder:
    """Stand-in for the Report callback; records (stage, message, pct) tuples."""
    def __init__(self):
        self.calls: list[tuple[str, str, float | None]] = []
    def __call__(self, stage: str, message: str, pct: float | None = None) -> None:
        self.calls.append((stage, message, pct))


def _write_channel(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "channel.yaml"
    p.write_text(textwrap.dedent(body), encoding="utf-8")
    return p


def test_relevance_enabled_true(tmp_path, monkeypatch):
    p = _write_channel(tmp_path, "relevance_filter: true\nname: X\n")
    monkeypatch.setattr(relevance, "CHANNEL_YAML", p)
    assert relevance._relevance_enabled() is True


def test_relevance_enabled_false_when_flag_false(tmp_path, monkeypatch):
    p = _write_channel(tmp_path, "relevance_filter: false\n")
    monkeypatch.setattr(relevance, "CHANNEL_YAML", p)
    assert relevance._relevance_enabled() is False


def test_relevance_enabled_false_when_key_absent(tmp_path, monkeypatch):
    p = _write_channel(tmp_path, "name: X\nniche: stuff\n")
    monkeypatch.setattr(relevance, "CHANNEL_YAML", p)
    assert relevance._relevance_enabled() is False


def test_relevance_enabled_false_when_file_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", tmp_path / "nope.yaml")
    assert relevance._relevance_enabled() is False


def test_relevance_enabled_false_on_malformed_yaml(tmp_path, monkeypatch):
    p = _write_channel(tmp_path, "relevance_filter: true\n  bad: : :\n")
    monkeypatch.setattr(relevance, "CHANNEL_YAML", p)
    assert relevance._relevance_enabled() is False


def test_channel_profile_returns_dict(tmp_path, monkeypatch):
    p = _write_channel(tmp_path, "name: BinaryFeed\nniche: AI news\n")
    monkeypatch.setattr(relevance, "CHANNEL_YAML", p)
    prof = relevance._channel_profile()
    assert prof["name"] == "BinaryFeed"


def test_channel_profile_empty_on_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", tmp_path / "nope.yaml")
    assert relevance._channel_profile() == {}


def test_channel_profile_empty_on_non_dict_yaml(tmp_path, monkeypatch):
    p = _write_channel(tmp_path, "- just\n- a\n- list\n")
    monkeypatch.setattr(relevance, "CHANNEL_YAML", p)
    assert relevance._channel_profile() == {}
    assert relevance._relevance_enabled() is False   # must not raise on non-dict


def _cands(n: int) -> list[dict]:
    return [{"id": "", "title": f"Post {i}", "source_handle": "r/x",
             "body": "b" * 500, "score": i} for i in range(n)]


def test_build_prompt_uses_synthetic_keys_and_truncates_body():
    prof = {"name": "BF", "niche": "AI news", "out_of_scope": ["crypto"]}
    prompt = relevance._build_relevance_prompt(_cands(2), prof)
    assert "c0" in prompt and "c1" in prompt
    assert "AI news" in prompt           # rubric embedded
    # body truncated to BODY_TRUNCATE chars (the 500-char body must not appear whole)
    assert "b" * (relevance.BODY_TRUNCATE + 1) not in prompt


def test_normalize_clamps_and_defaults():
    raw = [
        {"key": "c0", "relevance": 11, "keep": True, "reason": "x"},   # over -> 10
        {"key": "c1", "relevance": -3, "keep": True, "reason": "x"},   # under -> 0
        {"key": "c2", "relevance": "high", "keep": True, "reason": ""},# non-numeric -> neutral
        {"key": "c3", "relevance": None, "keep": True, "reason": ""},  # null -> neutral
        {"key": "c4", "relevance": 7},                                  # missing keep -> True
        {"key": "c5", "keep": True},                                    # missing relevance -> neutral
    ]
    out = relevance._normalize_verdicts(raw)
    assert out["c0"]["relevance"] == 10.0
    assert out["c1"]["relevance"] == 0.0
    assert out["c2"]["relevance"] == relevance.NEUTRAL_SCORE
    assert out["c3"]["relevance"] == relevance.NEUTRAL_SCORE
    assert out["c4"]["keep"] is True
    assert out["c5"]["relevance"] == relevance.NEUTRAL_SCORE


def test_normalize_skips_keyless_rows():
    out = relevance._normalize_verdicts([{"relevance": 5, "keep": True}])
    assert out == {}


def test_neutral_all_keeps_all():
    out = relevance._neutral_all(_cands(3))
    assert set(out) == {"c0", "c1", "c2"}
    assert all(v["keep"] and v["relevance"] == relevance.NEUTRAL_SCORE for v in out.values())


# --- fakes (mirror tests/test_ranking.py) ---
class _FakeBlock:
    def __init__(self, type_: str, input_: dict | None = None):
        self.type = type_
        self.input = input_ or {}

class _FakeResp:
    def __init__(self, blocks, stop_reason="end_turn"):
        self.content = blocks
        self.stop_reason = stop_reason

class _FakeMessages:
    def __init__(self, resp=None, exc=None):
        self._resp, self._exc, self.create_kwargs = resp, exc, None
    def create(self, **kwargs):
        self.create_kwargs = kwargs
        if self._exc is not None:
            raise self._exc
        return self._resp

class _FakeAnthropic:
    last_instance = None
    def __init__(self, *, resp=None, exc=None):
        self.messages = _FakeMessages(resp=resp, exc=exc)
    @classmethod
    def factory(cls, *, resp=None, exc=None):
        def _make(api_key):
            inst = cls(resp=resp, exc=exc)
            cls.last_instance = inst
            return inst
        return _make


def _verdict_block(verdicts, stop_reason="end_turn"):
    return _FakeResp([_FakeBlock("tool_use", {"verdicts": verdicts})], stop_reason)


def test_judge_api_path_maps_verdicts(monkeypatch, tmp_path):
    monkeypatch.setattr(relevance, "CHANNEL_YAML",
                        _write_channel(tmp_path, "name: BF\nniche: AI\n"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    resp = _verdict_block([
        {"key": "c0", "relevance": 9, "keep": True, "reason": "on-niche"},
        {"key": "c1", "relevance": 1, "keep": False, "reason": "crypto"},
    ])
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", _FakeAnthropic.factory(resp=resp))
    out = relevance.judge_relevance(_cands(2), _Recorder())
    assert out["c0"]["keep"] is True and out["c0"]["relevance"] == 9.0
    assert out["c1"]["keep"] is False
    # max_tokens was sized to the pool, tool_choice forced
    kwargs = _FakeAnthropic.last_instance.messages.create_kwargs
    assert kwargs["tool_choice"] == {"type": "tool", "name": "judge_relevance"}
    assert kwargs["model"] == "claude-sonnet-4-5"


def test_judge_fail_open_on_exception(monkeypatch, tmp_path):
    monkeypatch.setattr(relevance, "CHANNEL_YAML",
                        _write_channel(tmp_path, "name: BF\n"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.setattr(relevance.shutil, "which", lambda _: None)
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic",
                        _FakeAnthropic.factory(exc=RuntimeError("boom")))
    out = relevance.judge_relevance(_cands(3), _Recorder())
    assert set(out) == {"c0", "c1", "c2"}
    assert all(v["keep"] for v in out.values())


def test_judge_fail_open_no_client(monkeypatch, tmp_path):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", _write_channel(tmp_path, "name: BF\n"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(relevance.shutil, "which", lambda _: None)
    out = relevance.judge_relevance(_cands(2), _Recorder())
    assert all(v["relevance"] == relevance.NEUTRAL_SCORE for v in out.values())


def test_judge_max_tokens_truncation_fails_open(monkeypatch, tmp_path):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", _write_channel(tmp_path, "name: BF\n"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.setattr(relevance.shutil, "which", lambda _: None)
    resp = _verdict_block(
        [{"key": "c0", "relevance": 9, "keep": True, "reason": "x"}],
        stop_reason="max_tokens",
    )
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", _FakeAnthropic.factory(resp=resp))
    out = relevance.judge_relevance(_cands(3), _Recorder())
    # truncation -> whole call discarded -> neutral keep-all for all 3
    assert all(v["reason"] == "fail-open" for v in out.values())


def test_judge_low_coverage_fails_open(monkeypatch, tmp_path):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", _write_channel(tmp_path, "name: BF\n"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.setattr(relevance.shutil, "which", lambda _: None)
    # only 1 of 4 matched -> coverage 0.25 < floor -> fail open
    resp = _verdict_block([{"key": "c0", "relevance": 9, "keep": True, "reason": "x"}])
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", _FakeAnthropic.factory(resp=resp))
    out = relevance.judge_relevance(_cands(4), _Recorder())
    assert all(v["reason"] == "fail-open" for v in out.values())


def test_judge_ignores_hallucinated_keys_and_fills_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", _write_channel(tmp_path, "name: BF\n"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.setattr(relevance.shutil, "which", lambda _: None)
    # 3 candidates; model returns c0, c1 (coverage 0.67 ok), plus bogus "zzz"
    resp = _verdict_block([
        {"key": "c0", "relevance": 8, "keep": True, "reason": "x"},
        {"key": "c1", "relevance": 2, "keep": False, "reason": "y"},
        {"key": "zzz", "relevance": 5, "keep": True, "reason": "ghost"},
    ])
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", _FakeAnthropic.factory(resp=resp))
    out = relevance.judge_relevance(_cands(3), _Recorder())
    assert "zzz" not in out                       # hallucinated key dropped
    assert out["c0"]["keep"] is True
    assert out["c2"]["keep"] is True              # omitted -> default keep+neutral
    assert out["c2"]["relevance"] == relevance.NEUTRAL_SCORE


def test_judge_empty_pool(tmp_path, monkeypatch):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", _write_channel(tmp_path, "name: BF\n"))
    assert relevance.judge_relevance([], _Recorder()) == {}


def test_judge_no_tool_use_block_fails_open(monkeypatch, tmp_path):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", _write_channel(tmp_path, "name: BF\n"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    monkeypatch.setattr(relevance.shutil, "which", lambda _: None)
    # response with only a text block, no tool_use
    resp = _FakeResp([_FakeBlock("text")])
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", _FakeAnthropic.factory(resp=resp))
    out = relevance.judge_relevance(_cands(2), _Recorder())
    assert all(v["reason"] == "fail-open" for v in out.values())


def test_judge_cli_path(monkeypatch, tmp_path):
    monkeypatch.setattr(relevance, "CHANNEL_YAML", _write_channel(tmp_path, "name: BF\n"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(relevance.shutil, "which", lambda _: "/usr/bin/claude")

    class _Proc:
        returncode = 0
        stdout = '[{"key":"c0","relevance":7,"keep":true,"reason":"ok"},' \
                 '{"key":"c1","relevance":3,"keep":false,"reason":"no"}]'
        stderr = ""
    monkeypatch.setattr(relevance.subprocess, "run", lambda *a, **k: _Proc())
    out = relevance.judge_relevance(_cands(2), _Recorder())
    assert out["c0"]["relevance"] == 7.0 and out["c1"]["keep"] is False

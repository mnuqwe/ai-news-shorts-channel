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

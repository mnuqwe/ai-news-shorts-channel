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

# tests/test_reel_studio.py — Reel Studio: vision text gen + endpoints.
from __future__ import annotations

import base64
from pathlib import Path

from scripts.pipeline import caption as cap


def _write_png(p: Path) -> Path:
    # a 1x1 PNG so base64 encoding has real bytes
    p.write_bytes(base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="))
    return p


def test_reel_text_from_media_no_key_with_topic_falls_back(tmp_path, monkeypatch):
    # No API key → vision unavailable → fall back to text-only generate_reel(topic).
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(cap, "generate_reel",
                        lambda slide, guidance=None: {"title": "HIGGSFIELD SHIPS EXPLAINER",
                                                      "body": "Type a topic, get a documentary."})
    frame = _write_png(tmp_path / "frame.png")
    out = cap.generate_reel_text_from_media(frame, topic="Higgsfield ships Explainer")
    assert out["title"] == "HIGGSFIELD SHIPS EXPLAINER"
    assert out["body"] == "Type a topic, get a documentary."


def test_reel_text_from_media_no_key_no_topic_returns_blank(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    frame = _write_png(tmp_path / "frame.png")
    out = cap.generate_reel_text_from_media(frame, topic=None)
    assert out == {}


def test_reel_text_from_media_vision_parsed_and_sanitized(tmp_path, monkeypatch):
    # With a key, a fake vision client returns HEADING/BODY with an em dash;
    # result must be parsed and em-dash-stripped.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    frame = _write_png(tmp_path / "frame.png")

    class _Block:
        type = "text"
        text = "HEADING: CLAUDE — SHIPS\nBODY: It proposes drugs – fast."

    class _Resp:
        content = [_Block()]

    class _Msgs:
        def create(self, **kw):
            # ensure an image block was sent
            content = kw["messages"][0]["content"]
            assert any(b.get("type") == "image" for b in content)
            return _Resp()

    class _Client:
        messages = _Msgs()

    import sys, types
    fake = types.ModuleType("anthropic")
    fake.Anthropic = lambda api_key=None: _Client()
    monkeypatch.setitem(sys.modules, "anthropic", fake)

    out = cap.generate_reel_text_from_media(frame, topic="Claude ships")
    assert "—" not in out["title"] and "–" not in out["body"]
    assert out["title"] == "CLAUDE, SHIPS"
    assert out["body"] == "It proposes drugs, fast."

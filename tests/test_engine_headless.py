from __future__ import annotations

from pathlib import Path

from scripts.pipeline import engine


def test_path_constants_point_at_repo():
    # REPO_ROOT is two levels up from scripts/pipeline/engine.py
    assert engine.REPO_ROOT.name == "ai-news-shorts-channel"
    assert engine.PYTHON.endswith("/.venv/bin/python")
    assert engine.SCRIPTS == engine.REPO_ROOT / "scripts"
    assert engine.TEMPLATES_DIR == engine.REPO_ROOT / "renderer" / "templates"
    assert engine.AUTOPILOT_OUT == engine.REPO_ROOT / "output" / "autopilot"


def test_cancelled_error_is_exception():
    assert issubclass(engine.CancelledError, Exception)


def test_discover_delegates_to_sources(monkeypatch):
    seen = {}

    def fake_discover(sources, report):
        seen["sources"] = sources
        seen["report"] = report
        return [{"id": "x"}]

    monkeypatch.setattr(engine._sources, "discover", fake_discover)
    out = engine.discover({"reddit_subs": ["r/LocalLLaMA"]}, print)
    assert out == [{"id": "x"}]
    assert seen["sources"] == {"reddit_subs": ["r/LocalLLaMA"]}
    assert seen["report"] is print

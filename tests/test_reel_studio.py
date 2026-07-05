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
    # No API key + no CLI vision → fall back to text-only generate_reel(topic).
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    _no_subprocess(monkeypatch)   # CLI vision unavailable → chain reaches text fallback
    monkeypatch.setattr(cap, "generate_reel",
                        lambda slide, guidance=None: {"title": "HIGGSFIELD SHIPS EXPLAINER",
                                                      "body": "Type a topic, get a documentary."})
    frame = _write_png(tmp_path / "frame.png")
    out = cap.generate_reel_text_from_media(frame, topic="Higgsfield ships Explainer")
    assert out["title"] == "HIGGSFIELD SHIPS EXPLAINER"
    assert out["body"] == "Type a topic, get a documentary."


def test_reel_text_from_media_no_key_no_topic_returns_blank(tmp_path, monkeypatch):
    # No key, no CLI, no topic → nothing to generate from → blank.
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    _no_subprocess(monkeypatch)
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


def _no_subprocess(monkeypatch):
    # Make the text-only CLI fallback unavailable so generate_reel returns blanks.
    def _boom(*a, **k):
        raise FileNotFoundError("claude CLI not installed")
    monkeypatch.setattr(cap.subprocess, "run", _boom)


def test_reel_text_from_media_cli_vision_no_key(tmp_path, monkeypatch):
    # No API key, but the `claude` CLI reads the image (@path) → vision via CLI.
    # The CLI is invoked with the frame referenced in the prompt; em dashes stripped.
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    frame = _write_png(tmp_path / "frame.png")

    class _Result:
        returncode = 0
        stdout = "HEADING: DEEPMIND — SPEAKS\nBODY: Demis Hassabis on stage – live."
        stderr = ""

    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv
        return _Result()

    monkeypatch.setattr(cap.subprocess, "run", fake_run)
    out = cap.generate_reel_text_from_media(frame, topic="DeepMind talk")
    # the CLI was called and the frame path was referenced with @
    assert seen["argv"][0] == "claude"
    assert any("@" in str(a) and "frame.png" in str(a) for a in seen["argv"])
    # parsed + em-dash sanitized
    assert out["title"] == "DEEPMIND, SPEAKS"
    assert out["body"] == "Demis Hassabis on stage, live."


def test_reel_text_from_media_topic_fallback_runs_real_generate_reel(tmp_path, monkeypatch):
    # No key + no CLI → the real text-only generate_reel(topic) runs and returns blanks.
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    _no_subprocess(monkeypatch)
    frame = _write_png(tmp_path / "frame.png")
    out = cap.generate_reel_text_from_media(frame, topic="Claude ships")
    assert out == {"title": "", "body": ""}


def test_reel_text_from_media_key_but_unparseable_vision_falls_back(tmp_path, monkeypatch):
    # Key present but vision reply has no HEADING/BODY → empty parse → falls through
    # to the real text-only fallback (CLI raises) which returns blanks.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    _no_subprocess(monkeypatch)
    frame = _write_png(tmp_path / "frame.png")

    class _Block:
        type = "text"
        text = "no fields here"

    class _Resp:
        content = [_Block()]

    class _Msgs:
        def create(self, **kw):
            return _Resp()

    class _Client:
        messages = _Msgs()

    import sys, types
    fake = types.ModuleType("anthropic")
    fake.Anthropic = lambda api_key=None: _Client()
    monkeypatch.setitem(sys.modules, "anthropic", fake)

    out = cap.generate_reel_text_from_media(frame, topic="Claude ships")
    assert out == {"title": "", "body": ""}


def test_reel_text_from_media_key_but_frame_missing_uses_topic(tmp_path, monkeypatch):
    # Key present but frame does not exist → vision is skipped → text-only fallback
    # (CLI raises) returns blanks.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    _no_subprocess(monkeypatch)
    missing = tmp_path / "does_not_exist.png"
    out = cap.generate_reel_text_from_media(missing, topic="Claude ships")
    assert out == {"title": "", "body": ""}


def test_extract_frame_image_passthrough(tmp_path):
    from scripts.dashboard.server import _extract_frame
    img = _write_png(tmp_path / "media.png")
    out = _extract_frame(img, tmp_path / "frame.png")
    assert out == img            # image is its own frame; no extraction


def test_extract_frame_video_missing_returns_none(tmp_path):
    from scripts.dashboard.server import _extract_frame
    # a non-existent / invalid video → ffmpeg fails → None (never raises)
    out = _extract_frame(tmp_path / "nope.mp4", tmp_path / "frame.png")
    assert out is None


def test_safe_studio_dir_rejects_traversal():
    from scripts.dashboard.server import _safe_studio_dir
    assert _safe_studio_dir("../../etc") is None
    assert _safe_studio_dir("a/b") is None          # id is one segment only


def test_safe_studio_dir_accepts_plain_id():
    from scripts.dashboard.server import _safe_studio_dir, FEAT_ROOT
    d = _safe_studio_dir("2026-07-05-1430")
    assert d is not None
    assert str(d).startswith(str((FEAT_ROOT / "output" / "reel-studio").resolve()))


def test_upload_endpoint_saves_media_and_autogens(tmp_path, monkeypatch):
    import io
    from fastapi.testclient import TestClient
    import scripts.dashboard.server as srv

    # isolate output under tmp so the test never writes into the repo
    monkeypatch.setattr(srv, "REEL_STUDIO_DIR", tmp_path / "reel-studio")
    # deterministic id (no clock dependency)
    monkeypatch.setattr(srv, "_new_studio_id", lambda: "testid")
    # image passthrough → frame == media; stub the vision gen
    monkeypatch.setattr(srv.cap, "generate_reel_text_from_media",
                        lambda frame, topic=None: {"title": "T", "body": "B"})

    client = TestClient(srv.app)
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
    r = client.post("/api/reel-studio/upload",
                    files={"file": ("clip.png", io.BytesIO(png), "image/png")})
    assert r.status_code == 200
    j = r.json()
    assert j["id"] == "testid" and j["title"] == "T" and j["body"] == "B"
    assert (tmp_path / "reel-studio" / "testid" / "media.png").exists()


def test_regenerate_uses_topic(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import scripts.dashboard.server as srv
    monkeypatch.setattr(srv, "REEL_STUDIO_DIR", tmp_path / "reel-studio")
    d = tmp_path / "reel-studio" / "sid"; d.mkdir(parents=True)
    _write_png(d / "frame.png")
    seen = {}
    def fake(frame, topic=None):
        seen["topic"] = topic
        return {"title": "GROUNDED", "body": "Better."}
    monkeypatch.setattr(srv.cap, "generate_reel_text_from_media", fake)

    client = TestClient(srv.app)
    r = client.post("/api/reel-studio/regenerate", json={"id": "sid", "topic": "Higgsfield"})
    assert r.status_code == 200
    assert r.json()["title"] == "GROUNDED"
    assert seen["topic"] == "Higgsfield"


def test_caption_endpoint_reads_file(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import scripts.dashboard.server as srv
    monkeypatch.setattr(srv, "REEL_STUDIO_DIR", tmp_path / "reel-studio")
    d = tmp_path / "reel-studio" / "sid"; d.mkdir(parents=True)
    (d / "reel.caption.md").write_text("MY CAPTION", encoding="utf-8")

    client = TestClient(srv.app)
    r = client.get("/api/reel-studio/caption", params={"id": "sid"})
    assert r.status_code == 200 and r.json()["caption"] == "MY CAPTION"


def test_render_endpoint_builds_argv(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import scripts.dashboard.server as srv
    monkeypatch.setattr(srv, "REEL_STUDIO_DIR", tmp_path / "reel-studio")
    d = tmp_path / "reel-studio" / "sid"; d.mkdir(parents=True)
    (d / "media.mp4").write_bytes(b"x")

    captured = {}
    async def fake_spawn(argv, cwd, label, branch, target_dir=None):
        from fastapi.responses import JSONResponse as JR
        captured["argv"] = argv
        return JR({"run_id": "run-1", "cmd": " ".join(argv), "label": label, "branch": branch})
    monkeypatch.setattr(srv, "_spawn", fake_spawn)

    client = TestClient(srv.app)
    r = client.post("/api/reel-studio/render",
                    json={"id": "sid", "title": "T", "body": "B", "duration": 8})
    assert r.status_code == 200
    argv = captured["argv"]
    assert "scripts/make_reel.py" in argv
    assert "--title" in argv and "T" in argv
    assert "--duration" in argv and "8" in argv
    assert str(d / "reel.mp4") in argv


def test_reel_studio_reel_appears_in_gallery(tmp_path, monkeypatch):
    # A reel-studio dir with reel.mp4 must be picked up as a produced post
    # (reel.mp4 has no underscore, so it relies on the "reel.mp4" final-marker).
    import scripts.dashboard.server as srv
    studio = tmp_path / "output" / "reel-studio" / "sid"
    studio.mkdir(parents=True)
    (studio / "media.png").write_bytes(b"x")
    (studio / "reel.mp4").write_bytes(b"x")
    posts = srv._scan_dir_for_posts(tmp_path / "output", "feat", "output")
    dirs = [p["rel"] for p in posts]
    assert "reel-studio/sid" in dirs


def test_upload_rejects_oversized_file(tmp_path, monkeypatch):
    import io
    from fastapi.testclient import TestClient
    import scripts.dashboard.server as srv
    monkeypatch.setattr(srv, "REEL_STUDIO_DIR", tmp_path / "reel-studio")
    monkeypatch.setattr(srv, "_new_studio_id", lambda: "big")
    monkeypatch.setattr(srv, "MAX_UPLOAD_BYTES", 10)   # tiny cap for the test
    client = TestClient(srv.app)
    r = client.post("/api/reel-studio/upload",
                    files={"file": ("clip.png", io.BytesIO(b"x" * 100), "image/png")})
    assert r.status_code == 413
    # rejected upload leaves no folder behind
    assert not (tmp_path / "reel-studio" / "big").exists()

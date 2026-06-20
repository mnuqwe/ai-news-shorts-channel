from __future__ import annotations

import subprocess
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


import json


def test_item_output_dir_uses_candidate_id(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)
    d = engine._item_output_dir({"id": "abc123"})
    assert d == tmp_path / "abc123"
    assert d.is_dir()


def test_item_output_dir_falls_back_to_url_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)
    d = engine._item_output_dir({"url": "https://x.com/post/1"})
    # sha1(url)[:12] from sources.fallback_id
    assert d.parent == tmp_path
    assert len(d.name) == 12


def test_enrich_fetches_and_writes_post_json(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)

    def fake_fetch(url):
        return {
            "title": "Hello",
            "selftext": "Body text",
            "permalink": "/r/x/comments/abc123/hi/",
            "is_video": False,
            "is_gallery": False,
            "media_url": "",
            "gallery_urls": [],
            "_screenshot_bytes": b"PNGBYTES",
        }

    monkeypatch.setattr(engine, "fetch_post_playwright", fake_fetch)
    # stub later stages so this test only exercises the fetch slice
    monkeypatch.setattr(engine, "_download_media", lambda fp, od, rep, warnings=None: None)
    monkeypatch.setattr(engine, "_draft", lambda c, fp, rep: {"hook": "h"})

    stages = []
    c = {"id": "abc123", "url": "https://reddit.com/r/x/comments/abc123/hi/",
         "title": "Hello", "body": "Body text"}
    out = engine.enrich(c, "carousel", lambda s, m, p=None: stages.append((s, m, p)))

    out_dir = tmp_path / "abc123"
    assert out["screenshot"] == str(out_dir / "screenshot.png")
    assert (out_dir / "screenshot.png").read_bytes() == b"PNGBYTES"
    saved = json.loads((out_dir / "post.json").read_text())
    assert saved["title"] == "Hello"
    assert "_screenshot_bytes" not in saved  # popped before serialization
    assert ("enrich", "fetching post…", 0.2) in stages


def test_download_media_image(tmp_path, monkeypatch):
    out_dir = tmp_path
    calls = []

    def fake_download_file(url, dest):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"img")
        calls.append((url, dest))
        return dest

    monkeypatch.setattr(engine, "download_file", fake_download_file)
    full_post = {"is_video": False, "is_gallery": False,
                 "media_url": "https://i.redd.it/x.jpg", "gallery_urls": []}
    stages = []
    path = engine._download_media(full_post, out_dir,
                                  lambda s, m, p=None: stages.append((s, m, p)))
    assert path == str(out_dir / "media" / "01.jpg")
    assert calls[0][0] == "https://i.redd.it/x.jpg"
    assert ("enrich", "downloading media…", 0.5) in stages


def test_download_media_video_success(tmp_path, monkeypatch):
    out_dir = tmp_path

    def fake_ytdlp(url, dest_dir):
        dest_dir.mkdir(parents=True, exist_ok=True)
        f = dest_dir / "01.mp4"
        f.write_bytes(b"vid")
        return f

    monkeypatch.setattr(engine, "download_video_ytdlp", fake_ytdlp)
    full_post = {"is_video": True, "is_gallery": False,
                 "permalink": "/r/x/comments/abc/hi/", "media_url": "",
                 "gallery_urls": []}
    warnings: list[str] = []
    path = engine._download_media(full_post, out_dir, print, warnings=warnings)
    assert path == str(out_dir / "media" / "01.mp4")
    assert warnings == []


def test_download_media_video_failure_is_warning(tmp_path, monkeypatch):
    out_dir = tmp_path
    monkeypatch.setattr(engine, "download_video_ytdlp", lambda url, dd: None)
    full_post = {"is_video": True, "is_gallery": False,
                 "permalink": "/r/x/comments/abc/hi/", "media_url": "",
                 "gallery_urls": []}
    warnings: list[str] = []
    path = engine._download_media(full_post, out_dir, print, warnings=warnings)
    assert path is None
    assert warnings == ["video couldn't download — used screenshot"]


def test_draft_success(monkeypatch):
    seen = {}

    def fake_draft(topic, text=None):
        seen["topic"] = topic
        seen["text"] = text
        return {"hook": "BIG NEWS", "headline": "X"}

    monkeypatch.setattr(engine, "draft_from_topic", fake_draft)
    stages = []
    candidate = {"title": "New model drops", "body": "details here"}
    full_post = {"selftext": "long body", "subreddit": "LocalLLaMA"}
    draft = engine._draft(candidate, full_post,
                          lambda s, m, p=None: stages.append((s, m, p)))
    assert draft == {"hook": "BIG NEWS", "headline": "X"}
    assert "New model drops" in seen["topic"]
    assert ("enrich", "drafting copy…", 0.8) in stages


def test_draft_failure_returns_fallback(monkeypatch):
    def boom(topic, text=None):
        raise RuntimeError("no api key")

    monkeypatch.setattr(engine, "draft_from_topic", boom)
    candidate = {"title": "A long enough title for fallback", "body": ""}
    draft = engine._draft(candidate, {}, print)
    assert draft["hook"] == "A long enough title for fallback"[:60]
    assert draft["headline"] == "A long enough title for fallback"[:30]
    assert "error" in draft


from scripts.pipeline.registry import Template, TemplateFits, TemplateInputs


def _tmpl(name, kind, orch, carousel_kind=None, ratios=None):
    return Template(
        name=name, kind=kind, orchestrator=orch,
        ratios=ratios or [], fits=TemplateFits(), inputs=TemplateInputs(),
        path=Path("renderer/templates") / name, carousel_kind=carousel_kind,
    )


def test_build_command_carousel_cover(tmp_path):
    t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
    cfg = tmp_path / "cover.yaml"
    # With music: animated cover, no kind flag
    cmd = engine._build_command(t, cfg, tmp_path / "out", "square", has_music=True)
    assert cmd[0] == engine.PYTHON
    assert cmd[1] == str(engine.SCRIPTS / "make_carousel.py")
    assert "--config" in cmd and str(cfg) in cmd
    assert "--output" in cmd and str(tmp_path / "out") in cmd
    assert "--ratio" in cmd and "square" in cmd
    assert "--static" not in cmd and "--slide" not in cmd and "--screenshot" not in cmd
    # Without music: auto-downgrade to static
    cmd_no_music = engine._build_command(t, cfg, tmp_path / "out", "square", has_music=False)
    assert "--static" in cmd_no_music


def test_build_command_carousel_kinds(tmp_path):
    cfg = tmp_path / "c.yaml"
    out = tmp_path / "out"
    assert "--static" in engine._build_command(
        _tmpl("carousel-static", "carousel", "make_carousel.py", "static"), cfg, out, None)
    assert "--slide" in engine._build_command(
        _tmpl("carousel-slide", "carousel", "make_carousel.py", "slide"), cfg, out, None)
    assert "--screenshot" in engine._build_command(
        _tmpl("carousel-screenshot", "carousel", "make_carousel.py", "screenshot"), cfg, out, None)


def test_build_command_video(tmp_path):
    t = _tmpl("diy-style", "video", "make_video.py")
    cfg = tmp_path / "v.yaml"
    out = tmp_path / "out"
    cmd = engine._build_command(t, cfg, out, "vertical")
    assert cmd[1] == str(engine.SCRIPTS / "make_video.py")
    assert "--template" in cmd and "diy-style" in cmd
    # one output dir per item: --output-dir is OUT itself (no video_output split)
    assert "--output-dir" in cmd and str(out) in cmd
    # make_video has no --ratio flag
    assert "--ratio" not in cmd


def test_build_command_simple_video(tmp_path):
    t = _tmpl("simple-fade", "video", "make_simple_video.py")
    cfg = tmp_path / "s.yaml"
    out = tmp_path / "out"
    cmd = engine._build_command(t, cfg, out, "vertical")
    assert cmd[1] == str(engine.SCRIPTS / "make_simple_video.py")
    # VERIFIED (D6): make_simple_video.py uses --output (NOT --output-dir)
    # and DOES accept --template. No carousel kind flags.
    assert "--output" in cmd and str(out) in cmd
    assert "--output-dir" not in cmd
    assert "--template" in cmd and "simple-fade" in cmd
    assert "--static" not in cmd and "--slide" not in cmd and "--screenshot" not in cmd


def test_brand_key_mapping():
    assert engine._brand_key("r/LocalLLaMA") == "_default"
    assert engine._brand_key("Anthropic ships Claude") == "anthropic"
    assert engine._brand_key("OpenAI GPT-5") == "openai"
    assert engine._brand_key("Google Gemini update") == "google"
    assert engine._brand_key("Meta releases Llama") == "meta"
    assert engine._brand_key("Mistral large drops") == "mistral"
    assert engine._brand_key("xAI Grok update") == "xai"
    assert engine._brand_key("") == "_default"


def test_brand_key_no_substring_false_positives():
    # Word-boundary matching: brand keys must NOT match inside larger words.
    assert engine._brand_key("a metaphor for scaling") == "_default"  # not "meta"
    assert engine._brand_key("the googleplex tour") == "_default"     # not "google"
    assert engine._brand_key("openairlock testing") == "_default"     # not "openai"


import yaml


def _candidate_with_media(tmp_path, fmt):
    media = tmp_path / "src.jpg"
    media.write_bytes(b"img")
    return {
        "id": "abc", "title": "Anthropic ships Claude", "body": "body copy",
        "source_handle": "r/LocalLLaMA", "url": "https://x/abc",
        "media_path": str(media), "screenshot": None,
        "draft": {"hook": "swipe", "headline": "Claude Ships",
                  "body_bullets": ["one", "two"], "cta": "SWIPE FOR MORE →"},
        "format": fmt, "warnings": [],
    }


def test_write_config_carousel_cover_headline_from_draft(tmp_path):
    t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
    c = _candidate_with_media(tmp_path, "carousel")
    cfg = engine._write_config(c, t, "carousel", tmp_path, "square")
    data = yaml.safe_load(cfg.read_text())
    assert Path(data["slides_dir"]).is_dir()
    assert (Path(data["slides_dir"]) / "01.jpg").read_bytes() == b"img"
    assert data["ratio"] == "square"
    # D9: headline sources from draft["headline"], NOT draft["hook"], uppercased
    assert data["cover"]["headline"] == "CLAUDE SHIPS"
    assert data["cover"]["hook"] == "SWIPE FOR MORE →"
    assert "slide" not in data


def test_write_config_carousel_cover_headline_falls_back(tmp_path):
    t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
    c = _candidate_with_media(tmp_path, "carousel")
    c["draft"] = {"hook": "just a hook"}  # no headline -> fall back to hook
    cfg = engine._write_config(c, t, "carousel", tmp_path, "square")
    data = yaml.safe_load(cfg.read_text())
    assert data["cover"]["headline"] == "JUST A HOOK"


def test_write_config_carousel_slide(tmp_path):
    t = _tmpl("carousel-slide", "carousel", "make_carousel.py", "slide")
    c = _candidate_with_media(tmp_path, "carousel")
    cfg = engine._write_config(c, t, "carousel", tmp_path, "portrait")
    data = yaml.safe_load(cfg.read_text())
    assert "slide" in data and "body" in data["slide"]
    assert "cover" not in data


def test_write_config_carousel_total_slides_wired(tmp_path):
    # The slide count chosen on Screen 3 (candidate["_total_slides"]) must land
    # in the generated carousel config so make_carousel.py draws the right dots.
    t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
    c = _candidate_with_media(tmp_path, "carousel")
    c["_total_slides"] = 6
    cfg = engine._write_config(c, t, "carousel", tmp_path, "square")
    data = yaml.safe_load(cfg.read_text())
    assert data["total_slides"] == 6


def test_write_config_carousel_defaults_to_single_slide(tmp_path):
    # A solo post defaults to ONE slide even if the AI draft recommended more.
    # recommended_slides is intentionally ignored (one-slide-per-news model).
    t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
    c = _candidate_with_media(tmp_path, "carousel")
    c["draft"] = {"headline": "TEST", "body_bullets": ["a", "b", "c"],
                  "recommended_slides": 4}
    cfg = engine._write_config(c, t, "carousel", tmp_path, "square")
    data = yaml.safe_load(cfg.read_text())
    assert data["total_slides"] == 1


def test_write_config_carousel_explicit_total_slides_still_wins(tmp_path):
    # An explicit Setup-screen choice (_total_slides) is still honored.
    t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
    c = _candidate_with_media(tmp_path, "carousel")
    c["_total_slides"] = 5
    c["draft"] = {"headline": "TEST", "recommended_slides": 2}
    cfg = engine._write_config(c, t, "carousel", tmp_path, "square")
    data = yaml.safe_load(cfg.read_text())
    assert data["total_slides"] == 5


def test_write_config_carousel_screenshot_no_content(tmp_path):
    t = _tmpl("carousel-screenshot", "carousel", "make_carousel.py", "screenshot")
    c = _candidate_with_media(tmp_path, "carousel")
    cfg = engine._write_config(c, t, "carousel", tmp_path, None)
    data = yaml.safe_load(cfg.read_text())
    assert "cover" not in data and "slide" not in data


def test_write_config_video(tmp_path):
    t = _tmpl("diy-style", "video", "make_video.py")
    c = _candidate_with_media(tmp_path, "video")
    cfg = engine._write_config(c, t, "video", tmp_path, "vertical")
    data = yaml.safe_load(cfg.read_text())
    assert data["topic"] == "Anthropic ships Claude"
    assert data["template"] == "diy-style"
    assert data["brand"] == "anthropic"   # mapped from title
    assert data["voice"] == "af_alloy"
    assert data["duration_target"] == 35
    assert data["screenshot"] == c["media_path"]
    # one output dir per item (D7): config output_dir == the item dir itself
    assert data["output_dir"] == str(tmp_path)


def test_write_config_simple_video(tmp_path):
    t = _tmpl("simple-fade", "video", "make_simple_video.py")
    c = _candidate_with_media(tmp_path, "video")
    cfg = engine._write_config(c, t, "video", tmp_path, "vertical")
    data = yaml.safe_load(cfg.read_text())
    assert data["template"] == "simple-fade"
    assert data["screenshot"] == c["media_path"]
    assert "duration" in data
    # make_simple_video.py REQUIRES music (exit 2 otherwise) — always written
    assert "music" in data


def _member(tmp_path, name, *, headline, media=True, screenshot=False):
    cand = {"id": name, "title": f"{name} title",
            "source_handle": "r/LocalLLaMA",
            "draft": {"headline": headline}, "warnings": []}
    if media:
        m = tmp_path / f"{name}.jpg"; m.write_bytes(b"img")
        cand["media_path"] = str(m)
    if screenshot:
        s = tmp_path / f"{name}_ss.png"; s.write_bytes(b"ss")
        cand["screenshot"] = str(s)
    return cand


def test_write_group_config_one_slide_per_member(tmp_path):
    members = [
        _member(tmp_path, "a", headline="First Thing"),
        _member(tmp_path, "b", headline="Second Thing"),
        _member(tmp_path, "c", headline="Third Thing", media=False, screenshot=True),
    ]
    cfg = engine._write_group_config(
        title="Top 3 AI News Today", members=members,
        out_dir=tmp_path, ratio="square", music="",
    )
    data = yaml.safe_load(cfg.read_text())
    assert data["title"] == "Top 3 AI News Today"
    assert data["ratio"] == "square"
    assert len(data["slides"]) == 3
    assert data["slides"][0]["media"].endswith("a.jpg")
    assert data["slides"][2]["media"].endswith("c_ss.png")
    assert data["slides"][0]["title"] == "First Thing"
    assert data["slides"][2]["title"] == "Third Thing"


def test_write_group_config_drops_members_without_media(tmp_path):
    members = [
        _member(tmp_path, "a", headline="Keep Me"),
        {"id": "x", "title": "no media", "draft": {"headline": "Drop Me"}},
    ]
    cfg = engine._write_group_config(
        title="Theme", members=members, out_dir=tmp_path,
        ratio="square", music="",
    )
    data = yaml.safe_load(cfg.read_text())
    assert len(data["slides"]) == 1
    assert data["slides"][0]["title"] == "Keep Me"


class _FakePopen:
    """Minimal context-manager stand-in for subprocess.Popen."""
    def __init__(self, lines, returncode=0):
        self.stdout = iter(lines)
        self.returncode = returncode
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def terminate(self): pass
    def wait(self, timeout=None): return 0
    def kill(self): pass


def test_produce_group_runs_orchestrator_and_returns_dir(tmp_path, monkeypatch):
    members = [
        _member(tmp_path, "a", headline="One"),
        _member(tmp_path, "b", headline="Two"),
    ]
    out_dir = tmp_path / "grp"; out_dir.mkdir()

    captured = {}
    def fake_popen(cmd, **kw):
        captured["cmd"] = cmd
        return _FakePopen(["[1/4] staging…\n", "DONE\n"], returncode=0)
    monkeypatch.setattr(engine.subprocess, "Popen", fake_popen)

    msgs = []
    report = lambda stage, msg, pct=None: msgs.append((stage, msg))
    result = engine.produce_group(
        title="Top 2 AI News", members=members, out_dir=out_dir,
        ratio="square", report=report,
    )
    assert result == out_dir
    assert any("make_grouped_carousel.py" in str(x) for x in captured["cmd"])
    assert (out_dir / "group_config.yaml").exists()


def test_produce_group_nonzero_exit_raises(tmp_path, monkeypatch):
    members = [_member(tmp_path, "a", headline="One"),
               _member(tmp_path, "b", headline="Two")]
    out_dir = tmp_path / "grp"; out_dir.mkdir()
    monkeypatch.setattr(engine.subprocess, "Popen",
                        lambda cmd, **kw: _FakePopen(["boom\n"], returncode=2))
    import pytest
    with pytest.raises(RuntimeError, match="make_grouped_carousel.py exited 2"):
        engine.produce_group(title="T", members=members, out_dir=out_dir,
                             ratio="square", report=lambda *a, **k: None)


import threading

import pytest
from scripts.pipeline.state import ItemState


class _ClosableIter:
    """An iterator wrapper that records whether .close() was called."""
    def __init__(self, lines):
        self._it = iter(lines)
        self.closed = False

    def __iter__(self):
        return self

    def __next__(self):
        return next(self._it)

    def close(self):
        self.closed = True


class _FakeProc:
    """Stand-in for subprocess.Popen with a fixed stdout + exit code.
    Records whether terminate()/kill() were called so cancel tests can assert.
    Usable as a context manager (``with Popen(...) as proc:``) via __enter__/
    __exit__, which mirrors the real subprocess.Popen context-manager API:
    __exit__ closes stdout and sets returncode via wait()."""
    def __init__(self, lines, code, *, timeout_on_first_wait=False):
        self.stdout = _ClosableIter(lines)
        self._code = code
        self.returncode = None
        self.terminated = False
        self.killed = False
        # When True, the first call to wait(timeout=…) raises TimeoutExpired
        # (simulating a child that ignores SIGTERM); subsequent calls succeed.
        self._timeout_on_first_wait = timeout_on_first_wait
        self._wait_calls = 0

    # --- context-manager protocol (mirrors subprocess.Popen) ---
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.stdout.close()
        if self.returncode is None:
            self.wait()
        return False   # do not suppress exceptions

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.killed = True

    def wait(self, timeout=None):
        call_n = self._wait_calls
        self._wait_calls += 1
        if (self._timeout_on_first_wait
                and timeout is not None
                and call_n == 0):
            raise subprocess.TimeoutExpired(cmd=[], timeout=timeout)
        self.returncode = self._code
        return self._code


def test_produce_forwards_stdout_and_returns_path(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)
    monkeypatch.setattr(engine, "_write_config",
                        lambda c, t, f, od, r: od / "cfg.yaml")
    monkeypatch.setattr(engine.subprocess, "Popen",
                        lambda *a, **k: _FakeProc(["line one\n", "line two\n"], 0))

    t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
    c = {"id": "abc", "title": "T", "format": "carousel", "warnings": []}
    stages = []
    out = engine.produce(c, t, "carousel",
                         lambda s, m, p=None: stages.append((s, m, p)))
    assert out == tmp_path / "abc"
    assert ("produce", "line one", None) in stages
    assert ("produce", "line two", None) in stages


def test_produce_accepts_itemstate(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)
    monkeypatch.setattr(engine, "_write_config",
                        lambda c, t, f, od, r: od / "cfg.yaml")
    monkeypatch.setattr(engine.subprocess, "Popen",
                        lambda *a, **k: _FakeProc([], 0))
    t = _tmpl("diy-style", "video", "make_video.py")
    item = ItemState(candidate={"id": "vid1", "title": "T"},
                     format="video", template="diy-style")
    out = engine.produce(item, t, "video", print)
    assert out == tmp_path / "vid1"


def test_produce_raises_on_nonzero_exit(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)
    monkeypatch.setattr(engine, "_write_config",
                        lambda c, t, f, od, r: od / "cfg.yaml")
    monkeypatch.setattr(engine.subprocess, "Popen",
                        lambda *a, **k: _FakeProc(["boom\n"], 2))
    t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
    c = {"id": "abc", "title": "T", "format": "carousel", "warnings": []}
    with pytest.raises(RuntimeError, match=r"make_carousel\.py exited 2"):
        engine.produce(c, t, "carousel", print)


def test_produce_cancel_terminates_child(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)
    monkeypatch.setattr(engine, "_write_config",
                        lambda c, t, f, od, r: od / "cfg.yaml")
    proc = _FakeProc(["one\n", "two\n", "three\n"], 0)
    monkeypatch.setattr(engine.subprocess, "Popen", lambda *a, **k: proc)

    ev = threading.Event()
    ev.set()  # already cancelled before the first loop iteration
    t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
    c = {"id": "abc", "title": "T", "format": "carousel", "warnings": []}
    with pytest.raises(engine.CancelledError):
        engine.produce(c, t, "carousel", print, cancel_event=ev)
    assert proc.terminated is True  # terminate() was called
    # stdout must be closed by the `with Popen(...)` context manager
    assert proc.stdout.closed is True


def test_produce_cancel_kills_child_when_terminate_ignored(tmp_path, monkeypatch):
    """I1/I2: when the child ignores SIGTERM (wait(timeout=5) raises
    TimeoutExpired), produce() MUST escalate to kill() and still raise
    CancelledError.  The mocked tests previously hid this because _FakeProc.wait()
    always returned immediately."""
    monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)
    monkeypatch.setattr(engine, "_write_config",
                        lambda c, t, f, od, r: od / "cfg.yaml")
    # timeout_on_first_wait=True: first wait(timeout=5) raises TimeoutExpired
    proc = _FakeProc(["one\n", "two\n"], 0, timeout_on_first_wait=True)
    monkeypatch.setattr(engine.subprocess, "Popen", lambda *a, **k: proc)

    ev = threading.Event()
    ev.set()
    t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
    c = {"id": "abc", "title": "T", "format": "carousel", "warnings": []}
    with pytest.raises(engine.CancelledError):
        engine.produce(c, t, "carousel", print, cancel_event=ev)

    assert proc.terminated is True   # terminate() was called first
    assert proc.killed is True       # kill() was called after TimeoutExpired
    assert proc.stdout.closed is True  # stdout was closed via `with` block


def test_produce_stdout_closed_on_nonzero_exit(tmp_path, monkeypatch):
    """I3: stdout must be closed even when the subprocess exits non-zero."""
    monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)
    monkeypatch.setattr(engine, "_write_config",
                        lambda c, t, f, od, r: od / "cfg.yaml")
    proc = _FakeProc(["crash\n"], 1)
    monkeypatch.setattr(engine.subprocess, "Popen", lambda *a, **k: proc)

    t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
    c = {"id": "abc", "title": "T", "format": "carousel", "warnings": []}
    with pytest.raises(RuntimeError):
        engine.produce(c, t, "carousel", print)
    assert proc.stdout.closed is True


def test_download_media_video_missing_permalink_no_download(tmp_path, monkeypatch):
    """M5: when permalink is empty, vid_url is '' and download should be skipped."""
    calls = []
    monkeypatch.setattr(engine, "download_video_ytdlp",
                        lambda url, dd: calls.append(url) or None)
    full_post = {"is_video": True, "is_gallery": False,
                 "permalink": "",   # empty -> vid_url == ""
                 "media_url": "", "gallery_urls": []}
    warnings: list[str] = []
    path = engine._download_media(full_post, tmp_path, print, warnings=warnings)
    assert path is None
    # download_video_ytdlp must NOT be called with an empty URL
    assert calls == []
    assert warnings == ["video couldn't download — used screenshot"]


def _run_batch(items, templates_by_name, report):
    """Mirror the headless --no-tui / TUI worker loop: sequential, cap 1.
    A raised stage flips ONE item to error; the batch continues. This is the
    exact contract under test — no production code imports this helper.
    """
    import time as _time
    for it in items:
        try:
            it.stage = "enrich"
            it.last_update = _time.monotonic()
            engine.enrich(it.candidate, it.format, report)
            it.warnings = list(it.candidate.get("warnings", []))
            it.stage = "produce"
            it.last_update = _time.monotonic()
            tmpl = templates_by_name[it.template]
            out = engine.produce(it, tmpl, it.format, report)
            it.output_dir = str(out)
            it.stage = "done"
        except Exception as e:  # noqa: BLE001 — error isolation per spec §5.4
            report("error", str(e), None)
            it.stage = "error"


def test_batch_stage_order_error_isolation_and_warning(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)

    # --- stub all externals ---
    def fake_fetch(url):
        # item "bad" carries a (failing) video so we exercise the warning path
        is_video = "bad" in (url or "")
        return {
            "title": "T", "selftext": "body", "subreddit": "LocalLLaMA",
            "permalink": "/r/x/comments/abc/hi/",
            "is_video": is_video, "is_gallery": False,
            "media_url": "" if is_video else "https://i.redd.it/x.jpg",
            "gallery_urls": [], "_screenshot_bytes": b"PNG",
        }

    monkeypatch.setattr(engine, "fetch_post_playwright", fake_fetch)
    monkeypatch.setattr(engine, "download_file",
                        lambda u, d: (d.parent.mkdir(parents=True, exist_ok=True),
                                      d.write_bytes(b"i"), d)[-1])
    monkeypatch.setattr(engine, "download_video_ytdlp", lambda u, dd: None)  # always fails
    monkeypatch.setattr(engine, "draft_from_topic",
                        lambda topic, text=None: {"hook": "H", "headline": "HL",
                                                  "body_bullets": ["a", "b"]})

    # subprocess: ok for "good"/"bad" items, exit 2 for the "fail" item
    def fake_popen(cmd, **kw):
        fail = any("failcfg" in str(a) for a in cmd)
        return _FakeProc(["render line\n"], 2 if fail else 0)

    monkeypatch.setattr(engine.subprocess, "Popen", fake_popen)

    # stub subprocess.run for inner slide generation
    import types
    def fake_run(cmd, **kw):
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(engine.subprocess, "run", fake_run)

    # force the failing item's config path to contain "failcfg"
    orig_write = engine._write_config

    def patched_write(c, t, f, od, r):
        p = orig_write(c, t, f, od, r)
        if c["id"] == "fail":
            target = od / "failcfg.yaml"
            target.write_text(p.read_text(), encoding="utf-8")
            return target
        return p

    monkeypatch.setattr(engine, "_write_config", patched_write)

    cover = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
    templates = {"carousel-cover": cover}

    good = ItemState(candidate={"id": "good", "url": "https://r/good",
                                "title": "T", "body": "b", "warnings": []},
                     format="carousel", template="carousel-cover")
    warn = ItemState(candidate={"id": "bad", "url": "https://r/bad",
                                "title": "T", "body": "b", "warnings": []},
                     format="carousel", template="carousel-cover")
    fail = ItemState(candidate={"id": "fail", "url": "https://r/fail",
                                "title": "T", "body": "b", "warnings": []},
                     format="carousel", template="carousel-cover")

    stages = []
    _run_batch([good, warn, fail], templates,
               lambda s, m, p=None: stages.append((s, m, p)))

    # (1) stage order: enrich steps precede produce, for the first item
    stage_tokens = [s for (s, _m, _p) in stages]
    first_enrich = stage_tokens.index("enrich")
    first_produce = stage_tokens.index("produce")
    assert first_enrich < first_produce

    # (2) error isolation: fail flips to error, batch still finished good + warn
    assert good.stage == "done"
    assert warn.stage == "done"
    assert fail.stage == "error"
    error_reports = [(s, m) for (s, m, _p) in stages if s == "error"]
    assert any("make_carousel.py exited 2" in m for (_, m) in error_reports)

    # (3) video-download failure became a warning, not an error
    assert warn.warnings == ["video couldn't download — used screenshot"]
    assert good.warnings == []

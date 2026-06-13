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
    cmd = engine._build_command(t, cfg, tmp_path / "out", "square")
    assert cmd[0] == engine.PYTHON
    assert cmd[1] == str(engine.SCRIPTS / "make_carousel.py")
    assert "--config" in cmd and str(cfg) in cmd
    assert "--output" in cmd and str(tmp_path / "out") in cmd
    assert "--ratio" in cmd and "square" in cmd
    # cover has NO kind flag
    assert "--static" not in cmd and "--slide" not in cmd and "--screenshot" not in cmd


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

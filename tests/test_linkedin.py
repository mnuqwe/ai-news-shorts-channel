# tests/test_linkedin.py — LinkedIn post copy + PDF document-post assembly.
from __future__ import annotations

from pathlib import Path

from scripts.pipeline import caption as cap
from scripts.pipeline import linkedin_pdf as lp

SLIDES = [
    {"title": "GPT-5 BEATS DOCTORS AT DIAGNOSIS", "body": "It scored 92% on cases."},
    {"title": "META SHIPS BRAIN TYPING", "body": ["Type with your mind.", "No implant."]},
]


# ---- post copy ------------------------------------------------------------

def test_linkedin_prompt_is_anti_clickbait():
    p = cap._build_linkedin_prompt("AI WEEK", SLIDES)
    low = p.lower()
    assert "penalizes" in low               # anti-engagement-bait framing
    assert "140" in p                       # mobile fold budget
    assert "at most 3" in low               # hashtag cap
    assert "no links" in low
    assert "personal" in low                # personal-profile analyst voice
    assert "em dash" in low                 # no-em-dash rule injected
    # slide content is embedded
    assert "GPT-5 BEATS DOCTORS" in p
    assert "Type with your mind." in p      # list bodies joined


def test_linkedin_fallback_shape():
    fb = cap._fallback_linkedin("AI WEEK", SLIDES)
    assert "GPT-5 BEATS DOCTORS AT DIAGNOSIS" in fb
    assert "?" in fb                        # question CTA
    assert fb.count("#") <= 3               # hashtag cap holds
    assert "—" not in fb and "–" not in fb
    assert "@binaryfeed" not in fb          # no IG-style follow CTA


def test_generate_linkedin_caption_offline_fallback(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(cap.subprocess, "run",
                        lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    out = cap.generate_linkedin_caption("AI WEEK", SLIDES)
    assert out == cap._fallback_linkedin("AI WEEK", SLIDES)


def test_write_caption_md_platform_routing(tmp_path, monkeypatch):
    monkeypatch.setattr(cap, "generate_caption", lambda *a: "IG TEXT")
    monkeypatch.setattr(cap, "generate_linkedin_caption", lambda *a: "LI TEXT")
    ig = cap.write_caption_md(tmp_path, "T", SLIDES)
    li = cap.write_caption_md(tmp_path, "T", SLIDES, platform="linkedin")
    assert ig == tmp_path / "caption.md" and ig.read_text() == "IG TEXT"
    assert li == tmp_path / "linkedin" / "post.md" and li.read_text() == "LI TEXT"


# ---- PDF assembly ---------------------------------------------------------

def test_slug_is_public_title_safe():
    assert lp._slug("WORLD CUP ROBOT, GPT-LIVE & AI DOCTORS") == \
        "world-cup-robot-gpt-live-ai-doctors"
    assert lp._slug("") == "binaryfeed"
    assert lp._slug("a" * 100) == "a" * 60


def _touch(p: Path, data: bytes = b"x") -> Path:
    p.write_bytes(data)
    return p


def test_ordered_slide_files_reading_order(tmp_path):
    # deliberately created out of order, incl. a 2-digit index
    for name in ("slide_3.png", "cover.png", "slide_10.png", "slide_2.png"):
        _touch(tmp_path / name)
    _touch(tmp_path / "slide_2_media.png")   # SOURCE media — must be ignored
    _touch(tmp_path / "caption.md")
    order = [p.name for p in lp._ordered_slide_files(tmp_path)]
    assert order == ["cover.png", "slide_2.png", "slide_3.png", "slide_10.png"]


def test_ordered_slide_files_prefers_image_over_video_twin(tmp_path):
    _touch(tmp_path / "cover.png")
    _touch(tmp_path / "slide_2.mp4")
    _touch(tmp_path / "slide_2.png")
    order = [p.name for p in lp._ordered_slide_files(tmp_path)]
    assert order == ["cover.png", "slide_2.png"]


def test_html_pages_have_fixed_page_size(tmp_path):
    imgs = [_touch(tmp_path / "cover.png"), _touch(tmp_path / "slide_2.png")]
    html = lp._html_for_pages(imgs)
    assert "size: 1080px 1350px" in html
    assert html.count("<img") == 2
    assert "page-break-after: always" in html


def test_build_linkedin_pdf_no_slides_returns_none(tmp_path):
    assert lp.build_linkedin_pdf(tmp_path, "EMPTY") is None


def test_build_linkedin_pdf_never_raises(tmp_path, monkeypatch):
    # even an exploding browser must be swallowed (best-effort sidecar)
    _touch(tmp_path / "cover.png")
    def boom(*a, **k):
        raise RuntimeError("no browser")
    monkeypatch.setattr(lp, "_html_for_pages", boom)
    assert lp.build_linkedin_pdf(tmp_path, "T") is None


def test_build_linkedin_pdf_prunes_stale_pdf(tmp_path, monkeypatch):
    _touch(tmp_path / "cover.png")
    stale = tmp_path / "linkedin" / "binaryfeed-old-title.pdf"
    stale.parent.mkdir()
    _touch(stale)

    # fake out the browser: "print" by writing a marker file
    class _FakePage:
        def goto(self, *a, **k): pass
        def wait_for_load_state(self, *a, **k): pass
        def pdf(self, path, **k): Path(path).write_bytes(b"%PDF-1.4 fake")
    class _FakeBrowser:
        def new_page(self): return _FakePage()
        def close(self): pass
    class _FakePW:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        @property
        def chromium(self): return self
        def launch(self): return _FakeBrowser()

    import sys, types
    fake_mod = types.SimpleNamespace(sync_playwright=lambda: _FakePW())
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_mod)

    out = lp.build_linkedin_pdf(tmp_path, "NEW TITLE")
    assert out is not None and out.name == "binaryfeed-new-title.pdf"
    assert out.exists()
    assert not stale.exists()               # one PDF per batch

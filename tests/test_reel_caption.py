# tests/test_reel_caption.py — the SEO caption generated alongside each reel.
from __future__ import annotations

from scripts.pipeline import caption as cap


def test_strip_preamble_variants():
    for t in ("The caption:\n\nReal caption here.\nline2",
              "Caption:\nBody...",
              "Here's the caption:\n\nActual text",
              "Sure, here's the caption:\nText"):
        out = cap._strip_caption_preamble(t)
        low = out.lower()
        assert not low.startswith(("the caption", "caption:", "here", "sure")), out


def test_strip_preamble_chatty_sentence():
    # a whole chatty meta SENTENCE before a blank line must be dropped
    t = ("I'll write the caption directly since I have all the story details I need.\n\n"
         "Meta's new AI glasses can now see what you see 👓\n\n#AI #Reels")
    out = cap._strip_caption_preamble(t)
    assert out.startswith("Meta's new AI glasses")
    assert "I'll write" not in out


def test_strip_preamble_keeps_real_hook():
    # a real caption's first line is a hook, not a meta label — must be kept
    real = "Anthropic's Claude proposes new drugs 🧪\n\nMore details here."
    assert cap._strip_caption_preamble(real) == real


def test_strip_preamble_empty_safe():
    assert cap._strip_caption_preamble("") == ""
    assert cap._strip_caption_preamble("one line only") == "one line only"


def test_reel_fallback_has_seo_bones():
    fb = cap._fallback_reel("CLAUDE PROPOSES DRUGS", "It suggests candidates.")
    assert "@binaryfeed" in fb          # follow CTA
    assert "#Reels" in fb               # reel-specific tag
    assert "🔖" in fb                   # save trigger
    assert "—" not in fb and "–" not in fb   # no em/en dashes


def test_reel_caption_prompt_mentions_reel_and_seo():
    p = cap._build_reel_caption_prompt("HIGGSFIELD SHIPS EXPLAINER",
                                       "Type a topic, get a documentary.")
    low = p.lower()
    assert "reel" in low
    assert "search" in low              # SEO framing
    assert "hashtags" in low
    assert "em dash" in low             # no-em-dash rule injected


def test_generate_reel_caption_offline_fallback(monkeypatch):
    # no API key + claude CLI missing → clean fallback, never raises
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(cap.subprocess, "run",
                        lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError()))
    out = cap.generate_reel_caption("META SHIPS BRAIN TYPING", "Type with your mind.")
    assert "@binaryfeed" in out and "#Reels" in out


def test_write_reel_caption_md(tmp_path, monkeypatch):
    monkeypatch.setattr(cap, "generate_reel_caption", lambda t, b: "CAP TEXT")
    dest = tmp_path / "reels" / "reel_2_x.caption.md"
    out = cap.write_reel_caption_md(dest, "T", "B")
    assert out == dest and dest.read_text() == "CAP TEXT"

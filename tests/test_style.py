# tests/test_style.py — the no-em-dash rule is codified everywhere AI text is
# generated. These lock the sanitizer (the safety net that runs on every
# generated string) and confirm each generation module wires it in.
from __future__ import annotations

from scripts.pipeline.style import NO_EM_DASH_RULE, strip_em_dashes


def test_em_dash_becomes_comma():
    assert strip_em_dashes("Anthropic ships Claude — it proposes drugs.") == \
        "Anthropic ships Claude, it proposes drugs."


def test_tight_em_dash_between_words():
    assert strip_em_dashes("fast—cheap") == "fast, cheap"


def test_en_dash_break_becomes_comma():
    assert strip_em_dashes("A – B") == "A, B"


def test_numeric_range_keeps_hyphen():
    # ranges must stay readable, not turn into commas
    assert strip_em_dashes("3–5 seconds") == "3-5 seconds"
    assert strip_em_dashes("2024–2025") == "2024-2025"


def test_ascii_double_hyphen_standin():
    assert strip_em_dashes("Runway -- now with Nano Banana") == \
        "Runway, now with Nano Banana"


def test_no_dashes_is_unchanged():
    s = "A clean sentence with no dashes at all."
    assert strip_em_dashes(s) == s


def test_hyphenated_words_survive():
    # a normal hyphen inside a compound word is NOT a dash and must be kept
    assert strip_em_dashes("open-source state-of-the-art models") == \
        "open-source state-of-the-art models"


def test_idempotent():
    once = strip_em_dashes("A — B — C")
    assert strip_em_dashes(once) == once


def test_none_and_nonstring_safe():
    assert strip_em_dashes("") == ""
    assert strip_em_dashes(None) is None          # type: ignore[arg-type]


def test_rule_text_is_injectable():
    assert "em dash" in NO_EM_DASH_RULE.lower()
    assert "—" in NO_EM_DASH_RULE


# ---- wiring: every generator sanitizes its output --------------------------

def test_caption_parsers_strip_dashes():
    from scripts.pipeline.caption import _parse_cover, _parse_slide
    cov = _parse_cover("TITLE: THIS WEEK — IN AI\nSUBHEADING: Drugs, dances – and docs.")
    assert "—" not in cov["title"] and "–" not in cov["subtitle"]
    sl = _parse_slide("HEADING: Claude — ships\nBODY: It proposes drugs – fast.")
    assert "—" not in sl["title"] and "–" not in sl["body"]


def test_auto_draft_sanitizer_covers_all_prose_fields():
    from scripts.auto_draft import _sanitize_draft
    draft = {
        "hook": "Big — news", "headline": "META — BRAINS",
        "commentary": "A take — sharp", "voiceover_script": "One – two.",
        "cta": "Follow — daily", "key_stat": "3–5x",
        "body_bullets": ["First — point", "Second – point"],
        "section_labels": ["THE — NEWS"], "emphasis_words": ["META"],
        "voiceover_duration_sec": 30,   # non-prose, must pass through untouched
    }
    out = _sanitize_draft(draft)
    for k in ("hook", "headline", "commentary", "voiceover_script", "cta", "key_stat"):
        assert "—" not in out[k] and "–" not in out[k], k
    assert out["key_stat"] == "3-5x"    # numeric range keeps a hyphen
    for b in out["body_bullets"]:
        assert "—" not in b and "–" not in b
    assert out["voiceover_duration_sec"] == 30

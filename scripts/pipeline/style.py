#!/usr/bin/env python3
"""style.py — one place for BinaryFeed's generated-text style rules.

The channel's hard rule: **NO em dashes, ever** in any AI-generated copy
(headlines, bodies, captions, cover/slide/reel text, titles). Em dashes read as
"written by AI" and hurt the human voice we want.

This is codified two ways so it holds even when a model ignores the instruction:

  1. NO_EM_DASH_RULE — a prompt line injected into every generation prompt.
  2. strip_em_dashes() — a post-process applied to every generated string, so a
     stray em/en dash is rewritten before it can reach a slide or caption.

Import this everywhere AI text is generated; never re-state the rule inline.
"""
from __future__ import annotations

import re

# The instruction injected into every prose-generating prompt. Keep it short and
# unambiguous; the sanitizer below is the safety net if the model slips.
NO_EM_DASH_RULE = (
    "NEVER use em dashes or en dashes (— or –) anywhere in your output. "
    "This is a hard rule. Use a comma, a period, or 'and' instead. Do not use "
    "a spaced hyphen as a stand-in for an em dash either — rephrase the sentence."
)

# Dash characters that must never appear in generated copy:
#   — em dash, – en dash, ― horizontal bar, ‒ figure dash, ─ box-drawing dash,
#   and the typed ASCII "--"/"---" people use as an em-dash stand-in.
_EM_LIKE = "—―‒─"      # — ― ‒ ─  (true breaks)
_EN_DASH = "–"                        # –  (often a numeric range)


def strip_em_dashes(text: str) -> str:
    """Rewrite em/en dashes out of a generated string, readably.

    * A dash used as a sentence break (spaced, e.g. "A — B", "A -- B") becomes a
      comma: "A, B".
    * A tight em/en dash between words ("word—word") becomes ", ".
    * An en dash inside a number range ("3–5", "2024–2025") becomes a hyphen
      ("3-5") so ranges still read correctly.
    * Any leftover em-like char becomes a comma; leftover en dash becomes a hyphen.

    Idempotent and safe on text with no dashes. Never raises.
    """
    if not text or not isinstance(text, str):
        return text

    # 1. Numeric range with an en dash → hyphen (keep "3-5", "2024-2025").
    text = re.sub(r"(?<=\d)\s*[–—]\s*(?=\d)", "-", text)

    # 2. Spaced em/en dash used as a break → comma. " — ", " – ", "  —  " etc.
    text = re.sub(r"\s*[" + _EM_LIKE + _EN_DASH + r"]\s+", ", ", text)
    text = re.sub(r"\s+[" + _EM_LIKE + _EN_DASH + r"]\s*", ", ", text)

    # 3. Typed ASCII em-dash stand-ins: "--" / "---", spaced or tight → comma.
    text = re.sub(r"\s*-{2,}\s*", ", ", text)

    # 4. Any remaining tight em-like dash between characters → ", "; en dash → "-".
    text = re.sub(r"[" + _EM_LIKE + r"]", ", ", text)
    text = text.replace(_EN_DASH, "-")

    # 5. Tidy the artifacts the substitutions can create.
    text = re.sub(r"\s+,", ",", text)        # " ," → ","
    text = re.sub(r",{2,}", ",", text)       # ",," → ","
    text = re.sub(r",\s*\.", ".", text)      # ", ." → "."
    text = re.sub(r"[ \t]{2,}", " ", text)   # collapse runs of spaces
    text = re.sub(r"(^|\n)\s*,\s*", r"\1", text)   # leading comma on a line
    return text.strip()

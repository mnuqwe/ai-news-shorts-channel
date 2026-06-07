"""Layer 3 post-directory helpers.

Tiny utility module — kept dependency-free (stdlib only) so it imports cleanly
in any Python the operator writes later for Layer 4 prep, analytics, or
back-fills.

The /draft-top-3 slash command does NOT import this module — Claude Code
writes the files directly. This module is for downstream consumers.

Public API
----------
- make_slug(headline) -> str
- post_dir(date, slug) -> pathlib.Path
- validate_script(script) -> list[str]
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

# Repo root is two levels up from this file (scripts/post_helpers.py).
_REPO_ROOT = Path(__file__).resolve().parent.parent

# Slug rules
_SLUG_MAX_LEN = 60
_SLUG_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_SLUG_TRIM_HYPHENS = re.compile(r"^-+|-+$")

# script.json validator constants — mirror schemas/script.schema.json.
# This is a lightweight cross-check, NOT a full JSON Schema validator. For
# strict validation use ajv or python-jsonschema against the .schema.json file.
_REQUIRED_FIELDS = (
    "draft_id",
    "item_id",
    "source_url",
    "source_handle",
    "headline",
    "commentary_line",
    "voiceover_script",
    "voiceover_duration_sec",
    "body",
    "hook",
    "cta",
    "on_screen_text",
    "caption_ig",
    "caption_yt",
    "hashtags",
    "suggested_format",
    "b_roll_suggestions",
    "music_mood",
    "screenshot_subject",
    "platform_targets",
    "inauthentic_content_risk",
    "quality_gate_status",
    "quality_gate_reasons",
    "drafted_at",
    "model_used",
)
_VALID_FORMATS = {"single_screenshot", "carousel_3", "talking_head", "chart_callout"}
_VALID_MOODS = {"chill", "hype", "serious", "neutral"}
_VALID_PLATFORMS = {"instagram_reels", "youtube_shorts"}
_VALID_RISKS = {"low", "medium", "high"}
_VALID_GATE_STATUSES = {"passed", "failed", "manual_review"}
_HASHTAG_PATTERN = re.compile(r"^#[A-Za-z0-9_]+$")


def make_slug(headline: str) -> str:
    """Convert a headline to a kebab-case URL-safe slug.

    - ASCII-only, lowercase
    - Non-alphanumeric runs collapse to single hyphen
    - Trims leading/trailing hyphens
    - Truncates to 60 chars on a hyphen boundary when possible

    Examples
    --------
    >>> make_slug("Anthropic Solves Chemistry Benchmark!")
    'anthropic-solves-chemistry-benchmark'
    >>> make_slug("  Multiple   spaces & symbols/here  ")
    'multiple-spaces-symbols-here'
    """
    if not isinstance(headline, str) or not headline.strip():
        return "untitled"

    # Strip accents/diacritics → ASCII.
    normalized = unicodedata.normalize("NFKD", headline)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii")
    lowered = ascii_only.lower()
    hyphenated = _SLUG_NON_ALNUM.sub("-", lowered)
    trimmed = _SLUG_TRIM_HYPHENS.sub("", hyphenated)

    if not trimmed:
        return "untitled"

    if len(trimmed) <= _SLUG_MAX_LEN:
        return trimmed

    # Truncate at the last hyphen within the cap; fall back to hard cut.
    cut = trimmed[:_SLUG_MAX_LEN]
    last_hyphen = cut.rfind("-")
    if last_hyphen > _SLUG_MAX_LEN // 2:
        cut = cut[:last_hyphen]
    return _SLUG_TRIM_HYPHENS.sub("", cut)


def post_dir(date: str, slug: str) -> Path:
    """Return the absolute path to ``posts/<date>/<slug>/``.

    Does NOT create the directory — caller decides whether to ``mkdir``.

    Parameters
    ----------
    date : str
        ``YYYY-MM-DD`` (UTC). The /draft-top-3 slash command must produce
        UTC dates; passing a local-tz date here will silently misroute.
    slug : str
        Output of :func:`make_slug`.
    """
    return _REPO_ROOT / "posts" / date / slug


def validate_script(script: dict) -> list[str]:
    """Run lightweight structural checks on a script.json dict.

    Returns a list of human-readable error strings. Empty list = OK.
    This is NOT a full JSON Schema validator — it catches the
    most common drafting mistakes (missing required fields, wrong enum
    values, malformed hashtags, sub-floor body counts). For strict
    validation, run ajv or python-jsonschema against
    ``schemas/script.schema.json``.
    """
    errors: list[str] = []
    if not isinstance(script, dict):
        return ["script must be a JSON object"]

    # Required fields
    for field in _REQUIRED_FIELDS:
        if field not in script:
            errors.append(f"missing required field: {field}")

    # Enum checks
    fmt = script.get("suggested_format")
    if fmt is not None and fmt not in _VALID_FORMATS:
        errors.append(f"suggested_format must be one of {sorted(_VALID_FORMATS)}; got {fmt!r}")

    mood = script.get("music_mood")
    if mood is not None and mood not in _VALID_MOODS:
        errors.append(f"music_mood must be one of {sorted(_VALID_MOODS)}; got {mood!r}")

    risk = script.get("inauthentic_content_risk")
    if risk is not None and risk not in _VALID_RISKS:
        errors.append(f"inauthentic_content_risk must be one of {sorted(_VALID_RISKS)}; got {risk!r}")

    gate = script.get("quality_gate_status")
    if gate is not None and gate not in _VALID_GATE_STATUSES:
        errors.append(
            f"quality_gate_status must be one of {sorted(_VALID_GATE_STATUSES)}; got {gate!r}"
        )

    # Body bullets: 3-5 items
    body = script.get("body")
    if isinstance(body, list):
        if not (3 <= len(body) <= 5):
            errors.append(f"body must have 3-5 items; got {len(body)}")
    elif "body" in script:
        errors.append("body must be a list")

    # Hashtags: 10-15 items, each matching the channel pattern
    hashtags = script.get("hashtags")
    if isinstance(hashtags, list):
        if not (10 <= len(hashtags) <= 15):
            errors.append(f"hashtags must have 10-15 items; got {len(hashtags)}")
        for i, tag in enumerate(hashtags):
            if not isinstance(tag, str) or not _HASHTAG_PATTERN.match(tag):
                errors.append(f"hashtags[{i}]={tag!r} must match ^#[A-Za-z0-9_]+$")
    elif "hashtags" in script:
        errors.append("hashtags must be a list")

    # platform_targets: 1-2 unique values from the legal set
    platforms = script.get("platform_targets")
    if isinstance(platforms, list):
        if not (1 <= len(platforms) <= 2):
            errors.append(f"platform_targets must have 1-2 items; got {len(platforms)}")
        if len(set(platforms)) != len(platforms):
            errors.append("platform_targets items must be unique")
        for i, p in enumerate(platforms):
            if p not in _VALID_PLATFORMS:
                errors.append(f"platform_targets[{i}]={p!r} not in {sorted(_VALID_PLATFORMS)}")
    elif "platform_targets" in script:
        errors.append("platform_targets must be a list")

    # voiceover_duration_sec: int in [15, 60]
    dur = script.get("voiceover_duration_sec")
    if isinstance(dur, bool) or not isinstance(dur, int):
        if "voiceover_duration_sec" in script:
            errors.append("voiceover_duration_sec must be an integer")
    elif not (15 <= dur <= 60):
        errors.append(f"voiceover_duration_sec must be in [15, 60]; got {dur}")

    # commentary_line length floor (the YT compliance choke-point)
    commentary = script.get("commentary_line")
    if isinstance(commentary, str) and len(commentary) < 30:
        errors.append(f"commentary_line must be >=30 chars; got {len(commentary)}")

    # voiceover_script length floor
    vo = script.get("voiceover_script")
    if isinstance(vo, str) and len(vo) < 250:
        errors.append(f"voiceover_script must be >=250 chars; got {len(vo)}")

    return errors

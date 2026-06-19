# scripts/pipeline/relevance.py
"""Niche-relevance judge for live discovery.

judge_relevance() scores every scraped candidate 0-10 against the editable
channel.yaml niche profile and returns keep/drop verdicts. It NEVER raises:
any failure (no client, exception, malformed output, max_tokens truncation,
coverage below floor) degrades to "keep everything, neutral relevance".

Mirrors scripts/pipeline/ranking.py (tier-dispatch + normalize) and
scripts/auto_draft.py (claude -p template). Reuses RANK_MODEL — one source of
truth for the model id.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import yaml  # type: ignore

from . import Report
from .ranking import RANK_MODEL  # single source of truth for the Sonnet model id

log = logging.getLogger("pipeline.relevance")

REPO_ROOT = Path(__file__).resolve().parents[2]
CHANNEL_YAML = REPO_ROOT / "channel.yaml"

# Tunables (all enforced in code; JSON-schema bounds are advisory only).
BODY_TRUNCATE = 300          # chars of body sent to the judge (not tokens)
NEUTRAL_SCORE = 5.0          # mid-scale fallback relevance
COVERAGE_FLOOR = 0.5         # < this fraction matched -> whole call treated as failed

RELEVANCE_TOOL: dict[str, Any] = {
    "name": "judge_relevance",
    "description": "Score each candidate 0-10 for fit to the channel niche, and keep or drop it.",
    "input_schema": {
        "type": "object",
        "required": ["verdicts"],
        "properties": {
            "verdicts": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["key", "relevance", "keep", "reason"],
                    "properties": {
                        # synthetic per-call key (c0, c1, ...), echoed back — NOT the candidate id
                        "key": {"type": "string"},
                        "relevance": {"type": "number", "minimum": 0, "maximum": 10},
                        "keep": {"type": "boolean"},
                        "reason": {"type": "string"},  # prompt asks <=12 words; NOT validated
                    },
                },
            },
        },
    },
}


def _channel_profile() -> dict[str, Any]:
    """Load channel.yaml as a dict. Returns {} on missing/malformed (caller decides)."""
    try:
        if not CHANNEL_YAML.exists():
            return {}
        data = yaml.safe_load(CHANNEL_YAML.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, yaml.YAMLError):
        return {}


def _relevance_enabled() -> bool:
    """Master kill switch. True only when channel.yaml exists, parses, and sets
    relevance_filter: true. Absent key / missing file / malformed -> False (fail-safe)."""
    return bool(_channel_profile().get("relevance_filter", False))


def _candidate_view(candidates: list[dict]) -> list[dict]:
    """Compact projection sent to the judge — synthetic key + minimal fields ONLY.
    Never serialize the full candidate dict (it carries the bulky `raw` passthrough)."""
    view = []
    for i, c in enumerate(candidates):
        view.append({
            "key": f"c{i}",
            "title": c.get("title") or "",
            "source": c.get("source_handle") or "",
            "body": (c.get("body") or "")[:BODY_TRUNCATE],
        })
    return view


def _build_relevance_prompt(candidates: list[dict], profile: dict[str, Any]) -> str:
    """Embed channel.yaml as the rubric + the compact candidate view."""
    lines: list[str] = []
    lines.append("You are the content editor for a short-form video channel.")
    lines.append("Judge each post for fit to THIS channel's niche.\n")
    lines.append("# Channel profile (the rubric)")
    lines.append(f"name: {profile.get('name', '')}")
    lines.append(f"audience: {profile.get('audience', '')}")
    lines.append(f"niche: {profile.get('niche', '')}")
    if profile.get("in_scope"):
        lines.append("in_scope: " + "; ".join(str(s) for s in profile["in_scope"]))
    if profile.get("out_of_scope"):
        lines.append("out_of_scope: " + "; ".join(str(s) for s in profile["out_of_scope"]))
    if profile.get("tone_fit"):
        lines.append(f"tone_fit: {profile['tone_fit']}")
    lines.append("\n# Posts to judge")
    lines.append(json.dumps(_candidate_view(candidates), ensure_ascii=False))
    lines.append(
        "\nCall judge_relevance ONCE with one verdict per post. Echo each post's "
        '"key" exactly. relevance is 0-10 (10 = perfectly on-niche). keep=false for '
        "clearly off-niche posts (out_of_scope). Keep each reason under ~12 words."
    )
    return "\n".join(lines)


def _normalize_verdicts(raw: list[dict]) -> dict[str, dict]:
    """Map verdict rows to {synthetic_key: {relevance, keep, reason}}, clamping every
    field. A bad field degrades to neutral/keep; it must NEVER raise (an uncaught
    raise would discard the whole batch via the outer fail-open)."""
    out: dict[str, dict] = {}
    for r in raw or []:
        if not isinstance(r, dict):
            continue
        key = r.get("key")
        if not key:
            continue
        try:
            relevance_val = max(0.0, min(10.0, float(r.get("relevance", NEUTRAL_SCORE))))
        except (TypeError, ValueError):
            relevance_val = NEUTRAL_SCORE
        out[str(key)] = {
            "relevance": relevance_val,
            "keep": bool(r.get("keep", True)),
            "reason": str(r.get("reason", "")),
        }
    return out


def _neutral_all(candidates: list[dict]) -> dict[str, dict]:
    """Fail-open verdict set: keep every candidate at the neutral score."""
    return {
        f"c{i}": {"relevance": NEUTRAL_SCORE, "keep": True, "reason": "fail-open"}
        for i in range(len(candidates))
    }

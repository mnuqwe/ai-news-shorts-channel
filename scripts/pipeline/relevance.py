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

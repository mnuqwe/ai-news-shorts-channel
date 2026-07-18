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
from .llm import cli_model_args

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


def relevance_enabled() -> bool:
    """Public gate used by sources.discover(). Delegates to _relevance_enabled()
    at call time so tests can monkeypatch the private gate independently — do not
    collapse these into one function."""
    return _relevance_enabled()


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


def _build_relevance_prompt(
    candidates: list[dict], profile: dict[str, Any], theme: str | None = None
) -> str:
    """Embed channel.yaml as the rubric + the compact candidate view.

    When `theme` is given (a one-off roundup topic like "top AI usages in game
    dev"), it becomes the DOMINANT filter: posts are scored on fit to the theme
    and the channel niche is demoted to secondary context. This is what powers
    the work-backward-from-an-idea (`--theme`) flow."""
    lines: list[str] = []
    lines.append("You are the content editor for a short-form video channel.")
    if theme and theme.strip():
        lines.append(
            "\n# PRIMARY FILTER — curate this specific roundup\n"
            f"The editor is building a themed roundup: \"{theme.strip()}\".\n"
            "Score each post 0-10 on how well it fits THIS theme (10 = squarely "
            "on-theme; 0 = unrelated). keep=false for anything not clearly on-theme "
            "— be strict, a themed roundup must stay tight. The channel profile "
            "below is SECONDARY context (tone/audience), not the main filter.\n"
        )
    else:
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


def _max_tokens_for(n: int) -> int:
    """Size the output budget to the pool so a large verdict array isn't truncated."""
    return min(8192, 64 + 48 * n)


def _finalize(verdicts: dict[str, dict], candidates: list[dict]) -> dict[str, dict]:
    """Drop hallucinated keys, enforce coverage floor, fill omitted candidates.
    Returns either the merged verdict set or a full neutral keep-all on low coverage."""
    valid_keys = {f"c{i}" for i in range(len(candidates))}
    matched = {k: v for k, v in verdicts.items() if k in valid_keys}
    dropped = len(verdicts) - len(matched)
    if dropped:
        log.warning("relevance: dropped %d hallucinated verdict key(s)", dropped)
    coverage = (len(matched) / len(candidates)) if candidates else 1.0
    if coverage < COVERAGE_FLOOR:
        log.warning("relevance: coverage %.0f%% < floor — failing open", coverage * 100)
        return _neutral_all(candidates)
    # fill any omitted candidate with default keep+neutral
    for i in range(len(candidates)):
        matched.setdefault(f"c{i}", {"relevance": NEUTRAL_SCORE, "keep": True, "reason": ""})
    return matched


def _judge_via_api(candidates: list[dict], profile: dict, theme: str | None = None) -> dict[str, dict]:
    """Single Anthropic call with the forced tool. Raises on truncation or any error."""
    from anthropic import Anthropic
    resp = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"]).messages.create(
        model=RANK_MODEL,
        max_tokens=_max_tokens_for(len(candidates)),
        tools=[RELEVANCE_TOOL],
        tool_choice={"type": "tool", "name": "judge_relevance"},
        messages=[{"role": "user",
                   "content": _build_relevance_prompt(candidates, profile, theme)}],
    )
    if getattr(resp, "stop_reason", None) == "max_tokens":
        raise RuntimeError("relevance judge truncated (max_tokens)")
    tool_use = next((b for b in resp.content if b.type == "tool_use"), None)
    if tool_use is None:
        raise RuntimeError("relevance judge returned no tool_use block")
    return _normalize_verdicts(tool_use.input.get("verdicts", []))


def _judge_via_cli(candidates: list[dict], profile: dict, theme: str | None = None) -> dict[str, dict]:
    """Judge via the `claude` CLI. Asks for a bare JSON verdicts array. Raises on error."""
    prompt = (
        _build_relevance_prompt(candidates, profile, theme)
        + '\n\nRespond with ONLY a JSON array (no markdown, no prose) of objects: '
        '[{"key": <key>, "relevance": <0-10>, "keep": <bool>, "reason": <string>}]. '
        "One object per post above, echoing each key exactly."
    )
    # Pass the prompt on STDIN, not as an argv argument: a large candidate pool
    # (thousands of RSS/X rows) produces a prompt that exceeds the OS argv size
    # limit ("Argument list too long"), which would silently fail the judge open
    # and skip niche filtering entirely. `claude -p` reads the prompt from stdin
    # when no positional prompt is given.
    proc = subprocess.run(
        ["claude", "-p", *cli_model_args()], input=prompt,
        capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        raise RuntimeError(f"claude CLI failed (exit {proc.returncode}): {proc.stderr[:300]}")
    out = proc.stdout.strip()
    if "```json" in out:
        out = out.split("```json", 1)[1].split("```", 1)[0].strip()
    elif "```" in out:
        out = out.split("```", 1)[1].split("```", 1)[0].strip()
    raw = json.loads(out)
    if not isinstance(raw, list):
        raise RuntimeError("claude CLI did not return a JSON array of verdicts")
    return _normalize_verdicts(raw)


def judge_relevance(
    candidates: list[dict], report: Report, theme: str | None = None
) -> dict[str, dict]:
    """Score candidates against channel.yaml. Returns {c{i}: {relevance, keep, reason}}.

    When `theme` is given, it becomes the dominant filter (see
    _build_relevance_prompt) so posts are ranked by fit to that one-off roundup
    topic rather than the standing channel niche.

    Path (first available wins; any failure cascades): Anthropic API -> claude CLI
    -> fail open (neutral keep-all). NEVER raises; NEVER returns a partial/empty set
    for a non-empty pool."""
    if not candidates:
        return {}
    judging = f"theme “{theme.strip()}”" if (theme and theme.strip()) else "relevance"
    report("discover", f"judging {judging} of {len(candidates)} posts…", None)
    profile = _channel_profile()

    verdicts: dict[str, dict] | None = None
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            verdicts = _judge_via_api(candidates, profile, theme)
        except Exception as e:  # noqa: BLE001 — cascade to CLI/fail-open
            log.warning("relevance API failed, trying CLI/fail-open: %s", e)
            verdicts = None
    if verdicts is None and shutil.which("claude"):
        try:
            verdicts = _judge_via_cli(candidates, profile, theme)
        except Exception as e:  # noqa: BLE001 — cascade to fail-open
            log.warning("relevance CLI failed, failing open: %s", e)
            verdicts = None
    if verdicts is None:
        return _neutral_all(candidates)
    return _finalize(verdicts, candidates)

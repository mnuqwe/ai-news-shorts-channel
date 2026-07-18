# scripts/pipeline/ranking.py
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from typing import Any

from . import Report
from .registry import Template
from .llm import cli_model_args

log = logging.getLogger("pipeline.ranking")

RANK_MODEL = "claude-sonnet-4-5"   # same model id as auto_draft.py

RANK_TEMPLATES_TOOL: dict[str, Any] = {
    "name": "rank_templates",
    "description": "Score each candidate template 0-5 for how well it presents this post.",
    "input_schema": {
        "type": "object",
        "required": ["rankings"],
        "properties": {
            "rankings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["template", "score", "reason"],
                    "properties": {
                        "template": {
                            "type": "string",
                            "description": "Template name (must be one of the provided eligible names).",
                        },
                        "score": {
                            "type": "number",
                            "minimum": 0,
                            "maximum": 5,
                            "description": "Fit score, 0 (poor) to 5 (ideal).",
                        },
                        "reason": {
                            "type": "string",
                            "description": "One-line rationale, <=15 words.",
                        },
                    },
                },
            },
        },
    },
}


def hard_filter(
    candidate: dict,
    templates: list[Template],
    fmt: str,                      # "carousel" | "video"  (the chosen format)
    ratio: str | None = None,      # chosen ratio token, or None for "any"
) -> tuple[list[Template], list[tuple[Template, str]]]:
    """Code-only, free filter. Returns (eligible, rejected).

    rejected is a list of (template, reason) where reason is a short human string
    shown greyed in the UI. A template is rejected if ANY hold:
      - template.kind != fmt
            reason = f"needs {template.kind}, you chose {fmt}"
      - template.inputs.needs_media and candidate media_type == "none"
            and not candidate.has_screenshot
            reason = "needs media; post has none"
      - template.ratios and chosen ratio not in template.ratios   (ratio mismatch)
            reason = f"ratio {ratio} unsupported"
    Eligible templates preserve registry order.
    """
    eligible: list[Template] = []
    rejected: list[tuple[Template, str]] = []

    for t in templates:
        if t.kind != fmt:
            rejected.append((t, f"needs {t.kind}, you chose {fmt}"))
            continue
        has_media = (candidate.get("media_type") != "none") or bool(
            candidate.get("has_screenshot")
        )
        if t.inputs.needs_media and not has_media:
            rejected.append((t, "needs media; post has none"))
            continue
        if t.ratios and ratio is not None and ratio not in t.ratios:
            rejected.append((t, f"ratio {ratio} unsupported"))
            continue
        eligible.append(t)

    return eligible, rejected


def _fallback_scores(candidate: dict, templates: list[Template], fmt: str) -> list[dict]:
    """Rule-of-thumb derived from each template's `fits` block (spec §3.2).

    For each eligible template, score in [0.0, 5.0]:
        media_pt = 2.0 if candidate["media_type"] in template.fits.media else 0.0
        text_pt  = 2.0 if candidate["text_length"] in template.fits.text_length else 0.0
        base_pt  = 1.0                       # eligible-at-all baseline
        score    = media_pt + text_pt + base_pt     # 1.0 .. 5.0
    reason = "rule-of-thumb: media={hit/miss}, text={hit/miss}"
    Sorted DESCENDING by score; stable on registry order for ties.
    """
    cand_media = candidate.get("media_type")
    cand_text = candidate.get("text_length")

    scored: list[tuple[int, dict]] = []
    for idx, t in enumerate(templates):
        media_hit = cand_media in t.fits.media
        text_hit = cand_text in t.fits.text_length
        media_pt = 2.0 if media_hit else 0.0
        text_pt = 2.0 if text_hit else 0.0
        score = media_pt + text_pt + 1.0
        reason = (
            f"rule-of-thumb: media={'hit' if media_hit else 'miss'}, "
            f"text={'hit' if text_hit else 'miss'}"
        )
        scored.append((idx, {"template": t.name, "score": score, "reason": reason}))

    scored.sort(key=lambda pair: (-pair[1]["score"], pair[0]))
    return [item for _, item in scored]


def _build_rank_prompt(candidate: dict, templates: list[Template], fmt: str) -> str:
    """Build the user message describing the post + eligible templates for Claude."""
    lines: list[str] = []
    lines.append(f"You are choosing the best {fmt} template to present this post.")
    lines.append("")
    lines.append("# Post signals")
    lines.append(f"title: {candidate.get('title', '')}")
    lines.append(f"source: {candidate.get('source_handle', '')}")
    lines.append(f"media_type: {candidate.get('media_type', 'none')}")
    lines.append(f"text_length: {candidate.get('text_length', '')}")
    lines.append(f"has_screenshot: {bool(candidate.get('has_screenshot'))}")
    lines.append(f"score: {int(candidate.get('score') or 0)}")
    lines.append(f"num_comments: {int(candidate.get('num_comments') or 0)}")
    lines.append("")
    lines.append("# Eligible templates")
    for t in templates:
        lines.append(
            f"- {t.name}: best_for={t.fits.best_for!r}, "
            f"media={t.fits.media}, text_length={t.fits.text_length}"
        )
    lines.append("")
    lines.append(
        "Call rank_templates once. Score every template above 0-5 for how well it "
        "presents this post, with a one-line reason each."
    )
    return "\n".join(lines)


def rank_templates(
    candidate: dict,
    templates: list[Template],     # pass the ALREADY hard-filtered eligible list
    fmt: str,
    report: Report,
) -> list[dict]:
    """Soft rank. Returns a list of dicts, one per eligible template:
        {"template": str, "score": float, "reason": str}   # score in 0.0-5.0
    Sorted DESCENDING by score (UI pre-selects index 0).

    Path (first available wins; any failure cascades to the next):
      1. ANTHROPIC_API_KEY set -> one Anthropic call with RANK_TEMPLATES_TOOL
         (tool_choice forced), read tool_use.input["rankings"].
      2. `claude` CLI on PATH -> `claude -p` subprocess (Claude Code subscription),
         parse a JSON rankings array from stdout. Mirrors auto_draft.draft_from_cli.
      3. Else (or on any error above): _fallback_scores(...) — deterministic, offline.
    Emits report("rank", "scoring N templates…", None) then
    report("rank", "ranked: <top> (<score>)", 1.0).
    Never raises — any AI failure degrades to the next path.
    """
    report("rank", f"scoring {len(templates)} templates…", None)

    rankings: list[dict] | None = None
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            rankings = _rank_via_api(candidate, templates, fmt)
        except Exception as e:  # any API error -> next path
            log.warning("rank_templates API failed, trying CLI/fallback: %s", e)
            rankings = None

    if rankings is None and shutil.which("claude"):
        try:
            rankings = _rank_via_cli(candidate, templates, fmt)
        except Exception as e:  # any CLI error -> deterministic fallback
            log.warning("rank_templates CLI failed, using fallback: %s", e)
            rankings = None

    if rankings is None:
        rankings = _fallback_scores(candidate, templates, fmt)

    if rankings:
        top = rankings[0]
        report("rank", f"ranked: {top['template']} ({top['score']:.1f})", 1.0)
    else:
        report("rank", "ranked: (none eligible)", 1.0)
    return rankings


def _rank_via_api(candidate: dict, templates: list[Template], fmt: str) -> list[dict]:
    """Single Anthropic call with the forced RANK tool. Mirrors auto_draft.py.

    Returns the model's rankings, normalized to {template, score, reason} dicts
    restricted to the eligible template names and sorted DESCENDING by score.
    Raises on any error (caller degrades to the deterministic fallback).
    """
    from anthropic import Anthropic

    resp = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"]).messages.create(
        model=RANK_MODEL,
        max_tokens=1024,
        tools=[RANK_TEMPLATES_TOOL],
        tool_choice={"type": "tool", "name": "rank_templates"},
        messages=[
            {"role": "user", "content": _build_rank_prompt(candidate, templates, fmt)}
        ],
    )
    tool_use = next(b for b in resp.content if b.type == "tool_use")
    return _normalize_rankings(tool_use.input["rankings"], templates)


def _rank_via_cli(candidate: dict, templates: list[Template], fmt: str) -> list[dict]:
    """Rank via the `claude` CLI subprocess (Claude Code subscription, no API key).

    Mirrors auto_draft.draft_from_cli: builds the rank prompt, asks for a bare JSON
    rankings array, and parses it (tolerating ```json fences). Returns the same
    normalized {template, score, reason} dicts as _rank_via_api. Raises on any
    failure (caller degrades to the deterministic fallback).
    """
    prompt = (
        _build_rank_prompt(candidate, templates, fmt)
        + "\n\nRespond with ONLY a JSON array (no markdown fences, no prose) of "
        'objects: [{"template": <name>, "score": <0-5 number>, "reason": <string>}]. '
        "Include one object per eligible template listed above."
    )
    proc = subprocess.run(
        ["claude", "-p", *cli_model_args(), prompt],
        capture_output=True,
        text=True,
        check=False,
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
        raise RuntimeError("claude CLI did not return a JSON array of rankings")
    return _normalize_rankings(raw, templates)


def _normalize_rankings(raw: list[dict], templates: list[Template]) -> list[dict]:
    """Restrict rankings to eligible template names, coerce types, sort DESC by score.

    Shared by the API and CLI paths so both yield identical {template, score, reason}
    dicts in the same order.
    """
    valid_names = {t.name for t in templates}
    cleaned: list[dict] = []
    for r in raw:
        name = r.get("template")
        if name not in valid_names:
            continue
        cleaned.append(
            {
                "template": name,
                "score": float(r.get("score", 0.0)),
                "reason": str(r.get("reason", "")),
            }
        )
    cleaned.sort(key=lambda d: d["score"], reverse=True)
    return cleaned

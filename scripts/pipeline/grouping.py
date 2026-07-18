"""Thematic grouping — cluster candidates into themed bundles for multi-post carousels.

Two entry points:
  - suggest_groups(candidates) → auto-cluster all candidates into themes
  - find_theme(candidates)     → given a user's selection, find the common thread

Both use Claude to identify themes. Fallback: no grouping (each post standalone).
"""
from __future__ import annotations

import json
import logging
import os
import subprocess

from .style import NO_EM_DASH_RULE, strip_em_dashes
from .llm import cli_model_args

log = logging.getLogger("pipeline.grouping")

_GROUP_TOOL = {
    "name": "emit_groups",
    "description": "Cluster posts into thematic groups for carousel bundles.",
    "input_schema": {
        "type": "object",
        "required": ["groups"],
        "properties": {
            "groups": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["theme", "title", "post_ids"],
                    "properties": {
                        "theme": {
                            "type": "string",
                            "description": "Short theme tag (e.g. 'open-source-models', 'ai-games', 'policy')",
                        },
                        "title": {
                            "type": "string",
                            "description": "Carousel headline for this group (e.g. 'Top 5 Games People Built With AI This Week'). Engaging, scroll-stopping.",
                        },
                        "post_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "minItems": 2,
                            "description": "IDs of posts that belong to this group.",
                        },
                    },
                },
                "description": "Groups of 2+ posts sharing a theme. Posts that don't fit any group are omitted (standalone).",
            },
        },
    },
}

_THEME_TOOL = {
    "name": "emit_theme",
    "description": "Find the common thread in a set of selected posts.",
    "input_schema": {
        "type": "object",
        "required": ["title", "angle", "slide_order"],
        "properties": {
            "title": {
                "type": "string",
                "description": "Carousel headline for this themed bundle. Engaging, scroll-stopping, under 60 chars.",
            },
            "angle": {
                "type": "string",
                "description": "One-sentence editorial angle that ties these posts together.",
            },
            "slide_order": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Post IDs in the order they should appear as slides (narrative flow).",
            },
        },
    },
}


def suggest_groups(candidates: list[dict], min_group_size: int = 2) -> list[dict]:
    """Auto-cluster candidates into themed groups.

    Returns a list of dicts:
        {"theme": str, "title": str, "post_ids": [str, ...]}

    Posts that don't fit any group are not included (they stay standalone).
    Returns [] if clustering fails or no groups found.
    """
    if len(candidates) < min_group_size * 2:
        return []

    posts_summary = []
    for c in candidates:
        posts_summary.append({
            "id": c.get("id", ""),
            "title": c.get("title", ""),
            "source": c.get("source_handle", ""),
            "media_type": c.get("media_type", "none"),
        })

    prompt = (
        "You have these Reddit/news posts scraped today. Find thematic groups of 2+ posts "
        "that could be bundled into a single multi-slide carousel (e.g. 'Top 5 AI games this week', "
        "'3 new open-source models dropped today'). Only group posts that genuinely share a theme, "
        "don't force it. Posts that are standalone hot takes should NOT be grouped.\n\n"
        + NO_EM_DASH_RULE + "\n\n"
        f"Posts:\n{json.dumps(posts_summary, indent=2)}\n\n"
        "Call emit_groups with the clusters you find. If no natural groups exist, return an empty array."
    )

    groups = _call_claude(prompt, _GROUP_TOOL, "groups") or []
    for g in groups:
        if isinstance(g, dict) and isinstance(g.get("title"), str):
            g["title"] = strip_em_dashes(g["title"])
    return groups


def find_theme(candidates: list[dict]) -> dict | None:
    """Given a user's multi-select, find the common theme and suggest a carousel title.

    Returns {"title": str, "angle": str, "slide_order": [str, ...]} or None.
    """
    if len(candidates) < 2:
        return None

    posts_summary = []
    for c in candidates:
        posts_summary.append({
            "id": c.get("id", ""),
            "title": c.get("title", ""),
            "source": c.get("source_handle", ""),
            "body": (c.get("body") or "")[:200],
        })

    prompt = (
        "The user selected these posts to bundle into a themed carousel. "
        "Find what ties them together and suggest:\n"
        "1. An engaging carousel title (like 'Top 5 Games People Built With AI')\n"
        "2. The editorial angle (one sentence)\n"
        "3. The order they should appear as slides (narrative flow: hook first, payoff last)\n\n"
        + NO_EM_DASH_RULE + "\n\n"
        f"Selected posts:\n{json.dumps(posts_summary, indent=2)}"
    )

    theme = _call_claude(prompt, _THEME_TOOL, None)
    if isinstance(theme, dict) and isinstance(theme.get("title"), str):
        theme["title"] = strip_em_dashes(theme["title"])
    return theme


def _call_claude(prompt: str, tool: dict, extract_key: str | None):
    """Call Claude via API or CLI. Returns the tool output (or a specific key from it)."""
    # Try Anthropic API first
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if api_key:
        try:
            return _call_api(prompt, tool, extract_key, api_key)
        except Exception as e:
            log.warning("grouping API call failed: %s", e)

    # Fallback: claude CLI
    try:
        return _call_cli(prompt, tool, extract_key)
    except Exception as e:
        log.warning("grouping CLI call failed: %s", e)
        return [] if extract_key == "groups" else None


def _call_api(prompt: str, tool: dict, extract_key: str | None, api_key: str):
    """Use Anthropic API with forced tool_choice."""
    import anthropic
    client = anthropic.Anthropic(api_key=api_key)
    resp = client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=2000,
        tools=[tool],
        tool_choice={"type": "tool", "name": tool["name"]},
        messages=[{"role": "user", "content": prompt}],
    )
    for block in resp.content:
        if block.type == "tool_use":
            result = block.input
            return result.get(extract_key) if extract_key else result
    return [] if extract_key == "groups" else None


def _call_cli(prompt: str, tool: dict, extract_key: str | None):
    """Fallback: use `claude` CLI subprocess."""
    full_prompt = (
        f"{prompt}\n\nRespond ONLY with a JSON object matching this schema "
        f"(no markdown, no explanation):\n{json.dumps(tool['input_schema'], indent=2)}"
    )
    result = subprocess.run(
        ["claude", "-p", *cli_model_args(), full_prompt],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        return [] if extract_key == "groups" else None
    text = result.stdout.strip()
    # Strip markdown fences if present
    if text.startswith("```"):
        text = "\n".join(text.split("\n")[1:])
        if text.endswith("```"):
            text = text[:-3]
    data = json.loads(text)
    return data.get(extract_key) if extract_key else data

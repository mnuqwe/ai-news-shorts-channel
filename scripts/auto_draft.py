#!/usr/bin/env python3
"""
auto_draft.py — Auto-generate a video script from a topic via Claude API.

Uses Anthropic's tool-use to get structured output matching the diy-style
template's data contract.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

log = logging.getLogger("auto_draft")

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
from pipeline.style import NO_EM_DASH_RULE, strip_em_dashes
from pipeline.llm import cli_model_args

# The draft fields that hold generated PROSE (shown/spoken to the audience). Every
# one is run through strip_em_dashes() before the draft is returned, so the channel's
# no-em-dash rule holds even if the model ignores the prompt instruction.
_PROSE_FIELDS = ("hook", "headline", "commentary", "voiceover_script", "cta", "key_stat")
_PROSE_LIST_FIELDS = ("body_bullets", "section_labels", "emphasis_words")


def _sanitize_draft(draft: dict[str, Any]) -> dict[str, Any]:
    """Strip em/en dashes from every generated prose field of a draft, in place."""
    if not isinstance(draft, dict):
        return draft
    for k in _PROSE_FIELDS:
        if isinstance(draft.get(k), str):
            draft[k] = strip_em_dashes(draft[k])
    for k in _PROSE_LIST_FIELDS:
        v = draft.get(k)
        if isinstance(v, list):
            draft[k] = [strip_em_dashes(x) if isinstance(x, str) else x for x in v]
    return draft
VOICE_MD_PATH = REPO_ROOT / "voice" / "voice.md"
DRAFT_SYSTEM_PROMPT_PATH = REPO_ROOT / "prompts" / "make-video-draft.system.md"

EMIT_VIDEO_DRAFT_TOOL = {
    "name": "emit_video_draft",
    "description": "Emit the video script from a topic description.",
    "input_schema": {
        "type": "object",
        "required": [
            "hook", "headline", "body_bullets", "commentary",
            "voiceover_script", "cta", "voiceover_duration_sec",
            "section_labels", "key_stat", "emphasis_words",
        ],
        "properties": {
            "hook": {
                "type": "string",
                "description": "Opening hook text, <=12 words, a statement not a question. "
                               "NEVER use em dashes or en dashes (— or –); use a comma or period.",
            },
            "headline": {
                "type": "string",
                "description": "2-6 word headline. ENGAGEMENT-FIRST: the bold hook that stops the scroll. Spike curiosity with stakes, surprise, or a big claim the body backs up, e.g. 'GPT-4 BEATS REAL POLITICIANS', 'META: TYPE WITH YOUR BRAIN', 'ROBOTS DID SURGERY ALONE'. Never promise what the body can't deliver. Include the named entity (company/lab/product/person) when it adds punch or search value (Instagram indexes this), but clickable beats keyword-stuffed. Vague/poetic headlines are wrong: vague isn't clickable. NEVER use em dashes or en dashes (— or –); use a comma, period, or 'and'.",
            },
            "body_bullets": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 2,
                "maxItems": 3,
                "description": "2-3 sentences that READ AS ONE CONNECTED NARRATIVE. Write for a "
                               "smart but NON-TECHNICAL audience, no jargon, no acronyms without "
                               "explanation (say 'brain scan data' not 'fMRI', 'AI video tool' "
                               "not 'video diffusion model'). Each sentence flows from the "
                               "previous (what happened, why it matters to a normal person, "
                               "what it could mean). TONE: informative, genuinely interested, "
                               "easy to understand on first read, like explaining cool news to "
                               "a curious friend. NOT dismissive or debunking. Attribute claims "
                               "fairly ('X says') without sneering. Plain conversational phrasing, "
                               "<=15 words each. No telegraphic fragments, no filler. NEVER use em "
                               "dashes or en dashes (— or –); use a comma, period, or 'and'. NEVER mention "
                               "Reddit, subreddits, 'r/…', 'a Reddit thread', forums, or 'commenters', "
                               "even when the source is a Reddit post. Report the underlying story "
                               "as straight news (name the company/lab/product), not 'a thread argues'.",
            },
            "commentary": {
                "type": "string",
                "description": "Your original take: a stance/tradeoff/comparison, <=25 words. NOT a paraphrase of the headline. NEVER use em dashes or en dashes (— or –).",
            },
            "voiceover_script": {
                "type": "string",
                "description": "Full narration text for TTS, 60-120 words. Must include exactly one hard number from the topic.",
            },
            "cta": {
                "type": "string",
                "description": "Closing call-to-action, <=15 words.",
            },
            "voiceover_duration_sec": {
                "type": "integer",
                "minimum": 15,
                "maximum": 60,
                "description": "Estimated duration at ~150 wpm.",
            },
            "section_labels": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 3,
                "maxItems": 5,
                "description": "Monospace section labels for on-screen chapter markers (e.g. 'THE NEWS', 'WHY IT MATTERS', 'THE TAKE').",
            },
            "key_stat": {
                "type": "string",
                "description": "The single most impactful statistic as a short string for a pill badge (e.g. '3× faster', '98.7% accuracy').",
            },
            "emphasis_words": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
                "maxItems": 3,
                "description": "Words from the headline to color-highlight on screen.",
            },
            "recommended_slides": {
                "type": "integer",
                "minimum": 1,
                "maximum": 6,
                "description": "How many carousel slides this post deserves. 1 = single cover (memes, hot takes, one-liners). 3-5 = multi-slide (explainers, breakdowns, listicles). Match depth of content — don't pad thin posts.",
            },
            "category": {
                "type": "string",
                "enum": [
                    "AI NEWS", "AI SERIES", "RESEARCH", "OPEN SOURCE",
                    "TOOLS", "STARTUP", "REDDIT DISCUSSION", "PRODUCT LAUNCH",
                ],
                "description": "The single best content category for this post, shown as the gradient kicker label on the carousel slide. Pick by source/topic: a research paper → RESEARCH; an open-weights model → OPEN SOURCE; a dev tool/library → TOOLS; a company/funding story → STARTUP; a product/feature launch → PRODUCT LAUNCH; an AI film/video/trailer → AI SERIES; a Reddit thread/community discussion → REDDIT DISCUSSION; general news → AI NEWS.",
            },
        },
    },
}


def _load_system_prompt() -> str:
    """Load the system prompt, embedding voice.md if the template references it."""
    if DRAFT_SYSTEM_PROMPT_PATH.exists():
        prompt = DRAFT_SYSTEM_PROMPT_PATH.read_text(encoding="utf-8")
    else:
        prompt = _default_system_prompt()

    if "{{voice.md}}" in prompt and VOICE_MD_PATH.exists():
        voice_md = VOICE_MD_PATH.read_text(encoding="utf-8")
        prompt = prompt.replace("{{voice.md}}", voice_md)
    return prompt


def _default_system_prompt() -> str:
    voice = ""
    if VOICE_MD_PATH.exists():
        voice = VOICE_MD_PATH.read_text(encoding="utf-8")
    return f"""You are the staff writer for "AI News Shorts," a daily short-form video channel for builders. Given a topic (and optionally longer article text), produce a structured short-form video script by calling the emit_video_draft tool exactly once.

# Brand voice
{voice}

# Output rules
1. Call emit_video_draft exactly once. Do not write prose.
2. Every claim in voiceover_script must be supportable from the topic/text provided.
3. commentary must be YOUR original framing: a stance, not a paraphrase of the topic.
4. Use exactly ONE hard number in the voiceover_script (from the topic/text, never invented).
5. section_labels: exactly 3-5 monospace labels for on-screen section dividers.
6. emphasis_words: pick 1-3 words from headline that should be color-highlighted.
7. key_stat: the single most impactful statistic as a short string.
8. Match all length budgets from the voice doc.
9. voiceover_script should be 60-120 words for a 30-45 second video.
10. recommended_slides: be HONEST about depth. Memes, hot takes, one-image posts = 1. Multi-point explainers with substance = 3-5. NEVER pad; a forced 5-slide carousel from a one-liner post looks desperate.
11. category: pick the single best label (AI NEWS, AI SERIES, RESEARCH, OPEN SOURCE, TOOLS, STARTUP, REDDIT DISCUSSION, PRODUCT LAUNCH) by source/topic: research paper is RESEARCH, open model is OPEN SOURCE, dev tool is TOOLS, company/funding is STARTUP, product/feature is PRODUCT LAUNCH, AI film/video is AI SERIES, Reddit thread is REDDIT DISCUSSION, else AI NEWS.
12. {NO_EM_DASH_RULE}
"""


def draft_from_api(topic: str, text: str | None = None) -> dict[str, Any]:
    """Call Anthropic API with tool-use to generate a structured draft."""
    try:
        from anthropic import Anthropic
    except ImportError as e:
        raise RuntimeError(
            "anthropic package not installed; run `pip install anthropic`"
        ) from e

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY not set. Set it or use draft_from_cli() as fallback."
        )

    client = Anthropic(api_key=api_key)
    system_prompt = _load_system_prompt()

    user_msg = f"# Topic\n{topic}"
    if text:
        user_msg += f"\n\n# Article text\n{text}"
    user_msg += "\n\n# Task\nDraft the video script. Call emit_video_draft once."

    log.info("[auto_draft] calling Claude API (topic=%d chars, text=%d chars)",
             len(topic), len(text or ""))

    resp = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=1500,
        system=system_prompt,
        tools=[EMIT_VIDEO_DRAFT_TOOL],
        tool_choice={"type": "tool", "name": "emit_video_draft"},
        messages=[{"role": "user", "content": user_msg}],
    )

    tool_use = next((b for b in resp.content if b.type == "tool_use"), None)
    if tool_use is None:
        raise RuntimeError("Claude did not call the emit_video_draft tool")

    draft = _sanitize_draft(tool_use.input)
    log.info("[auto_draft] OK headline=%r duration=%ds",
             draft.get("headline", "?"), draft.get("voiceover_duration_sec", 0))
    return draft


def draft_from_cli(topic: str, text: str | None = None) -> dict[str, Any]:
    """Fallback: invoke `claude` CLI subprocess (uses Claude Code subscription)."""
    system_prompt = _load_system_prompt()
    user_msg = f"Topic: {topic}"
    if text:
        user_msg += f"\n\nArticle text: {text}"
    user_msg += "\n\nRespond with ONLY a JSON object matching this schema (no markdown fences, no explanation):\n"
    user_msg += json.dumps(EMIT_VIDEO_DRAFT_TOOL["input_schema"]["properties"], indent=2)

    full_prompt = f"{system_prompt}\n\n---\n\n{user_msg}"

    log.info("[auto_draft] falling back to claude CLI subprocess")
    proc = subprocess.run(
        ["claude", "-p", *cli_model_args(), full_prompt],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"claude CLI failed (exit {proc.returncode}): {proc.stderr[:500]}")

    output = proc.stdout.strip()
    # Try to extract JSON from the output (may be wrapped in markdown fences)
    if "```json" in output:
        output = output.split("```json")[1].split("```")[0].strip()
    elif "```" in output:
        output = output.split("```")[1].split("```")[0].strip()

    try:
        draft = json.loads(output)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Failed to parse claude CLI output as JSON: {e}\nOutput: {output[:500]}")

    draft = _sanitize_draft(draft)
    log.info("[auto_draft] OK via CLI headline=%r", draft.get("headline", "?"))
    return draft


def draft_from_topic(topic: str, text: str | None = None) -> dict[str, Any]:
    """Auto-generate a draft. Tries API first, falls back to CLI."""
    if os.environ.get("ANTHROPIC_API_KEY"):
        return draft_from_api(topic, text)
    # Try CLI fallback
    try:
        return draft_from_cli(topic, text)
    except (FileNotFoundError, RuntimeError) as e:
        raise RuntimeError(
            f"No ANTHROPIC_API_KEY set and claude CLI failed: {e}\n"
            "Set ANTHROPIC_API_KEY or ensure `claude` is on PATH."
        ) from e

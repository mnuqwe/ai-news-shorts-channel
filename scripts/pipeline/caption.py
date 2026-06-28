#!/usr/bin/env python3
"""caption.py — generate an Instagram caption for a grouped carousel.

Given the carousel title + per-slide (title, body) pairs, ask Claude for a
scroll-stopping IG caption: a hook line, a short readable summary of the
stories, and a set of hashtags. Voice matches voice/voice.md — for a
non-technical audience, informative and genuinely interested (not hypey,
not debunking).

Used by:
  * make_grouped_carousel.py — writes caption.md at the end of a render
  * dashboard server.py — POST /api/generate-caption to (re)generate on demand

Never raises: returns a sensible fallback caption on any failure.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

HASHTAG_BANK = (
    "#AI #AINews #ArtificialIntelligence #TechNews #MachineLearning "
    "#FutureTech #Innovation #OpenAI #DeepMind #TechReels"
)


def _build_prompt(title: str, slides: list[dict]) -> str:
    lines = [
        "You are an Instagram growth strategist writing the caption for "
        "BinaryFeed — a channel posting cool, share-worthy AI & tech news as "
        "carousels for a smart but NON-TECHNICAL audience. The niche is: AI "
        "news, new AI tools & products, cool AI projects, and wow-factor tech.",
        "",
        f"Carousel title: {title}",
        "",
        "Slides in this carousel:",
    ]
    for i, s in enumerate(slides, 1):
        body = s.get("body")
        if isinstance(body, list):
            body = " ".join(body)
        lines.append(f"{i}. {s.get('title','')} — {body or ''}".strip())
    lines += [
        "",
        "Write the caption to MAXIMIZE REACH using how Instagram actually works "
        "in 2025 — Instagram is now a SEARCH ENGINE (SEO), and saves + shares + "
        "comments are the strongest reach signals. Follow ALL of these:",
        "",
        "1. SEARCHABLE FIRST LINE (most important): the first ~125 characters are "
        "   what shows before '...more' AND what Instagram indexes for search. "
        "   Front-load it with a scroll-stopping hook that NATURALLY contains the "
        "   main search keywords a person would type — e.g. 'AI', 'AI news', and "
        "   the specific named entities/topics in this post (lab names, product "
        "   names, the technology). No clickbait, no hype words "
        "   ('insane','mind-blowing','game-changing').",
        "2. KEYWORD-RICH BODY (SEO): in 2-4 short, plain-language sentences, weave "
        "   in the real keywords and named entities (people, companies, products, "
        "   the tech) naturally — these are indexed for search. Explain WHY each "
        "   story matters to a normal person. Never keyword-stuff; it must read "
        "   like a human wrote it.",
        "3. ENGAGEMENT TRIGGER: include ONE explicit save/share/comment prompt that "
        "   fits the content — e.g. 'Save this for later 🔖', 'Send this to someone "
        "   who loves AI', or a genuine question that invites comments. Saves and "
        "   shares drive reach more than likes.",
        "4. CTA: a soft 'follow @binaryfeed for daily AI news' line.",
        "5. HASHTAGS (last line, 12-15): tiered for discovery — mix BROAD reach "
        "   tags (#AI #AINews #TechNews #ArtificialIntelligence), MID niche tags "
        "   (#MachineLearning #GenerativeAI #AITools #FutureTech #LLM), and "
        "   SPECIFIC/long-tail tags built from THIS post's actual entities & "
        "   topics (e.g. #OpenAI #GPT5 a named product/person/field). Specific "
        "   tags rank you in less-crowded search results.",
        "",
        "FORMAT: short paragraphs separated by line breaks for skimmability. Use "
        "<=4 tasteful emojis as visual anchors (never replacing words). Keep total "
        "length punchy (Instagram truncates ~125 chars and readability drops past "
        "~300 words). Output ONLY the caption text — no preamble, no explanation, "
        "no markdown headers.",
    ]
    return "\n".join(lines)


def _fallback(title: str, slides: list[dict]) -> str:
    heads = [s.get("title", "").strip() for s in slides if s.get("title")]
    bullets = "\n".join(f"• {h}" for h in heads)
    return (
        f"{title} 🧠\n\n"
        f"Today's most interesting AI & tech stories:\n{bullets}\n\n"
        f"Follow @binaryfeed for daily AI news — no hype, just the cool stuff.\n\n"
        f"{HASHTAG_BANK}"
    )


def generate_caption(title: str, slides: list[dict]) -> str:
    """Return an IG caption string. Falls back to a simple template on failure."""
    prompt = _build_prompt(title, slides)
    try:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if api_key:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            resp = client.messages.create(
                model="claude-sonnet-4-5",
                max_tokens=600,
                messages=[{"role": "user", "content": prompt}],
            )
            text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
            return text or _fallback(title, slides)
        # CLI fallback (uses the Claude Code subscription)
        result = subprocess.run(
            ["claude", "-p", prompt], capture_output=True, text=True, timeout=60,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except Exception:  # noqa: BLE001 — never kill the caller
        pass
    return _fallback(title, slides)


def write_caption_md(out_dir: Path, title: str, slides: list[dict]) -> Path:
    """Generate the caption and write it to out_dir/caption.md. Returns the path."""
    caption = generate_caption(title, slides)
    p = out_dir / "caption.md"
    p.write_text(caption, encoding="utf-8")
    return p

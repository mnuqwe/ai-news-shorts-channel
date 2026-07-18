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
import base64
import mimetypes
from pathlib import Path

from .style import NO_EM_DASH_RULE, strip_em_dashes
from .llm import cli_model_args

# These are all LOW-EFFORT text tasks (captions, reel/cover/slide headings). Use
# a small, fast, cheap model — never Opus/Fable. API calls pin the Sonnet id; the
# `claude` CLI fallback splices cli_model_args() (see llm.py) so it does NOT
# inherit the expensive session model (Opus 4.8).
_API_MODEL = "claude-sonnet-4-5"

# Shared HEADING/BODY instruction lines for reel copy. Kept as a single source of
# truth so the reel text-only prompt (_build_reel_prompt) and the vision prompt
# (_build_reel_vision_prompt) can't drift.
_REEL_HEADING_BODY_RULES = [
    "- HEADING: a tight hook, <=6 words. LEAD WITH THE NAMED ENTITY (the "
    "  company/product/person) — it both stops the scroll and is what people "
    "  search. Open a NARROW curiosity gap: name the subject and hint at the "
    "  stakes, but hold back the resolution (the number, the result, the how). "
    "  A bit of tension is good; over-promising is not. Must make sense on its "
    "  own with no video. NO teaser shapes ('you won't believe', 'this one "
    "  thing'), NO hype adjectives.",
    "- BODY: exactly ONE short plain-language sentence, <=14 words, that CLOSES "
    "  the gap the heading opened — deliver the concrete fact it held back (the "
    "  number, the named result, what actually happened). Grounded and specific, "
    "  never a restatement or amplification of the heading. If this sentence "
    "  could sit under any other story, it's too vague — add the real detail.",
]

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
        "~300 words). Output ONLY the caption text, no preamble, no explanation, "
        "no markdown headers.",
        "",
        NO_EM_DASH_RULE,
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
                model=_API_MODEL,
                max_tokens=600,
                messages=[{"role": "user", "content": prompt}],
            )
            text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
            return strip_em_dashes(text) or _fallback(title, slides)
        # CLI fallback (uses the Claude Code subscription)
        result = subprocess.run(
            ["claude", "-p", *cli_model_args(), prompt], capture_output=True, text=True, timeout=60,
        )
        if result.returncode == 0 and result.stdout.strip():
            return strip_em_dashes(result.stdout.strip())
    except Exception:  # noqa: BLE001 — never kill the caller
        pass
    return _fallback(title, slides)


def _build_reel_caption_prompt(title: str, body: str) -> str:
    """Prompt for an SEO-optimized Instagram REEL caption from one story.

    A reel is a single vertical video (not a swipeable carousel), so the caption
    describes ONE story. Same 2025 Instagram-as-search-engine playbook as the
    carousel caption, tuned for a reel."""
    return "\n".join([
        "You are an Instagram growth strategist writing the caption for a "
        "BinaryFeed REEL — a single vertical video of ONE cool, share-worthy AI "
        "or tech story, for a smart but NON-TECHNICAL audience. The niche is AI "
        "news, new AI tools & products, cool AI projects, and wow-factor tech.",
        "",
        f"The reel's on-screen heading: {title}",
        f"The reel's on-screen line: {body}",
        "",
        "Write the caption to MAXIMIZE REACH the way Instagram actually works in "
        "2025: it is a SEARCH ENGINE (SEO), and saves + shares + comments drive "
        "reach far more than likes. Follow ALL of these:",
        "",
        "1. SEARCHABLE FIRST LINE (most important): the first ~125 characters show "
        "   before '...more' AND are indexed for search. Front-load a scroll-"
        "   stopping hook that NATURALLY contains the keywords a person would type: "
        "   'AI', and the specific named entity in this story (the company, lab, "
        "   product, or person). No clickbait, no hype words.",
        "2. KEYWORD-RICH BODY (SEO): 1-3 short plain-language sentences that weave "
        "   in the real named entities (company/product/person) and explain WHY "
        "   this matters to a normal person. Read like a human, never keyword-stuff.",
        "3. ENGAGEMENT TRIGGER: ONE explicit save/share/comment prompt that fits "
        "   (e.g. 'Save this 🔖', 'Send this to someone into AI', or a real "
        "   question that invites replies).",
        "4. CTA: a soft 'follow @binaryfeed for daily AI news' line.",
        "5. HASHTAGS (last line, 10-15): tiered — BROAD (#AI #AINews #TechNews "
        "   #ArtificialIntelligence), MID (#MachineLearning #GenerativeAI #AITools "
        "   #FutureTech #Reels), and SPECIFIC/long-tail built from THIS story's "
        "   entities (a named product/person/field). Include #Reels / #AIReels.",
        "",
        "FORMAT: short paragraphs separated by line breaks. Use <=4 tasteful "
        "emojis as anchors (never replacing words). Keep it punchy. Output ONLY "
        "the caption text, no preamble, no explanation, no markdown headers.",
        "",
        NO_EM_DASH_RULE,
    ])


_PREAMBLE_OPENERS = (
    "the caption", "caption:", "here's the caption", "here is the caption",
    "here's your caption", "here's a caption", "sure, here's the caption",
    "i'll write", "i will write", "i'll craft", "let me write", "since i have",
    "i have all", "here you go", "here's your reel", "here's the reel caption",
)


def _strip_caption_preamble(text: str) -> str:
    """Drop a leading META line/sentence the model sometimes adds despite 'output
    ONLY the caption' — e.g. 'The caption:', 'Here's the caption:', or a whole
    chatty sentence like "I'll write the caption directly since I have all the
    story details I need."

    Strategy: if the first block (up to the first blank line) looks like meta
    rather than caption content, drop it. A first block is treated as meta when
    it starts with a known preamble opener, OR is a single short line that ends
    in a colon. Never removes real caption content (the hook)."""
    t = (text or "").strip()
    if not t:
        return t
    # split off the first paragraph (up to the first blank line)
    parts = t.split("\n\n", 1)
    first_block = parts[0].strip()
    rest = parts[1].lstrip() if len(parts) == 2 else ""
    low = first_block.lower()
    looks_meta = (
        any(low.startswith(op) for op in _PREAMBLE_OPENERS)
        or (len(first_block) <= 60 and first_block.endswith(":") and "\n" not in first_block)
    )
    # only strip if there IS real caption content after it
    if looks_meta and rest:
        return rest
    # single-line colon label with the caption on the next line (no blank line)
    lines = t.split("\n", 1)
    if len(lines) == 2 and len(lines[0]) <= 60 and lines[0].strip().endswith(":"):
        return lines[1].lstrip()
    return t


def _fallback_reel(title: str, body: str) -> str:
    line = (title or "").strip()
    sub = (body or "").strip()
    return (
        f"{line} 🧠\n\n"
        f"{sub}\n\n"
        f"Save this for later 🔖 and follow @binaryfeed for daily AI news, "
        f"no hype, just the cool stuff.\n\n"
        f"{HASHTAG_BANK} #Reels #AIReels"
    )


def generate_reel_caption(title: str, body: str) -> str:
    """Return an SEO-optimized IG caption for a single-story REEL. Falls back to
    a simple template on any failure (never raises)."""
    prompt = _build_reel_caption_prompt(title, body)
    try:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if api_key:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            resp = client.messages.create(
                model=_API_MODEL,
                max_tokens=600,
                messages=[{"role": "user", "content": prompt}],
            )
            text = "".join(b.text for b in resp.content
                           if getattr(b, "type", "") == "text").strip()
            return strip_em_dashes(_strip_caption_preamble(text)) or _fallback_reel(title, body)
        result = subprocess.run(
            ["claude", "-p", *cli_model_args(), prompt], capture_output=True, text=True, timeout=60,
        )
        if result.returncode == 0 and result.stdout.strip():
            return strip_em_dashes(_strip_caption_preamble(result.stdout.strip()))
    except Exception:  # noqa: BLE001 — never kill the caller
        pass
    return _fallback_reel(title, body)


def _build_reel_vision_prompt(topic: str | None = None) -> str:
    """Prompt for reel heading + subheading generated by LOOKING at a media frame,
    optionally grounded by a short topic line. Same reel-copy rules as
    _build_reel_prompt, but the visual comes from the attached image."""
    lines = [
        "You are writing the on-screen text for an Instagram REEL (a single "
        "vertical video) for BinaryFeed, a channel posting share-worthy AI & tech "
        "news for a smart but NON-TECHNICAL audience. Informative and genuinely "
        "interested, never hypey (no 'insane', 'mind-blowing', 'game-changing').",
        "",
        "You are shown ONE frame from the reel's video/image. A reel is WATCHED, "
        "not swiped, so the text must be LIGHT and instantly readable, front-loaded "
        "to hook a scrolling viewer in the first second.",
    ]
    if topic and topic.strip():
        lines += ["", f"This clip is about: {topic.strip()}",
                  "Use that as the story; the frame shows how it looks."]
    else:
        lines += ["", "Infer the story from what the frame shows."]
    lines += [
        "",
        "Write:",
        *_REEL_HEADING_BODY_RULES,
        "",
        NO_EM_DASH_RULE,
        "",
        "Reply with EXACTLY two lines and nothing else:",
        "HEADING: <the heading>",
        "BODY: <the one-sentence body>",
    ]
    return "\n".join(lines)


def generate_reel_text_from_media(frame_path, topic: str | None = None) -> dict:
    """Return {'title': ..., 'body': ...} — reel heading + subheading generated by
    looking at a frame of the media via Claude vision, optionally grounded by a
    short topic line.

    Fallback chain (never raises):
      1. Vision via the Anthropic API (needs ANTHROPIC_API_KEY): image block.
      2. Vision via the `claude` CLI (Claude Code subscription): the frame is
         referenced with an @path so the CLI reads the actual image.
      3. Text-only from the topic line, if one was given (generate_reel).
      4. Else return {} so the caller leaves the fields blank for manual entry.
    """
    frame_path = Path(frame_path)
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    # 1. API vision (image block).
    if api_key and frame_path.exists():
        try:
            import anthropic
            data = base64.standard_b64encode(frame_path.read_bytes()).decode("ascii")
            media_type = mimetypes.guess_type(str(frame_path))[0] or "image/png"
            client = anthropic.Anthropic(api_key=api_key)
            resp = client.messages.create(
                model=_API_MODEL,
                max_tokens=200,
                messages=[{"role": "user", "content": [
                    {"type": "image", "source": {"type": "base64",
                                                 "media_type": media_type, "data": data}},
                    {"type": "text", "text": _build_reel_vision_prompt(topic)},
                ]}],
            )
            text = "".join(b.text for b in resp.content
                           if getattr(b, "type", "") == "text").strip()
            parsed = _parse_slide(text)
            if parsed.get("title") or parsed.get("body"):
                return parsed
        except Exception:  # noqa: BLE001 — fall through to the CLI/text fallback
            pass
    # 2. CLI vision — the claude CLI reads a local image via an @path reference.
    if frame_path.exists():
        try:
            prompt = (f"Look at the image @{frame_path.resolve()}\n\n"
                      + _build_reel_vision_prompt(topic))
            result = subprocess.run(
                ["claude", "-p", *cli_model_args(), prompt], capture_output=True, text=True,
                timeout=120, stdin=subprocess.DEVNULL,
            )
            if result.returncode == 0 and result.stdout.strip():
                parsed = _parse_slide(result.stdout)
                if parsed.get("title") or parsed.get("body"):
                    return parsed
        except Exception:  # noqa: BLE001 — fall through to the text fallback
            pass
    # 3. Text-only from the topic line, if we have one.
    if topic and topic.strip():
        return generate_reel({"title": topic.strip(), "body": ""})
    return {}


def write_reel_caption_md(caption_path: Path, title: str, body: str) -> Path:
    """Generate an SEO reel caption and write it to `caption_path`. Returns it."""
    caption_path.parent.mkdir(parents=True, exist_ok=True)
    caption_path.write_text(generate_reel_caption(title, body), encoding="utf-8")
    return caption_path


def _build_cover_prompt(slides: list[dict], guidance: str | None = None) -> str:
    """Prompt Claude for a carousel COVER title + subheading from the slides.
    `guidance` is optional free-text from the user describing the tone/angle
    they want (e.g. 'punchy and bold', 'lead with the company names')."""
    lines = [
        "You are writing the COVER of an Instagram carousel for BinaryFeed — a "
        "channel posting share-worthy AI & tech news for a smart but "
        "NON-TECHNICAL audience.",
        "",
        "The carousel contains these story slides:",
    ]
    for i, s in enumerate(slides, 1):
        body = s.get("body")
        if isinstance(body, list):
            body = " ".join(body)
        lines.append(f"{i}. {s.get('title','')} — {body or ''}".strip())
    lines += [
        "",
        "Write the cover's TITLE and SUBHEADING. They do OPPOSITE jobs — the "
        "title raises a question that stops the scroll; the subheading answers it "
        "with the facts:",
        "- TITLE: 3-7 words, ALL CAPS. Hooky but CREDIBLE. Open a NARROW curiosity "
        "  gap — name the real subject and the stakes, hold back only the "
        "  resolution — and lead with a searchable keyword ('AI', or the biggest "
        "  company/product/person in the stories) since Instagram indexes the "
        "  title. Specificity is what makes it clickable AND trustworthy: prefer "
        "  a concrete angle over a vague tease. Good: 'THE WEEK AI GOT PHYSICAL', "
        "  'OPENAI, META & GOOGLE MADE MOVES', 'AI THAT PROPOSES NEW DRUGS'. "
        "  BANNED: empty superlatives ('CHANGED EVERYTHING', 'OUT OF CONTROL', "
        "  'INSANE'), teaser shapes ('YOU WON'T BELIEVE'), and poetic/abstract "
        "  lines ('HUMANITY DECODES AND BUILDS'). Never promise what the slides "
        "  can't back — one bait-and-switch costs future reach.",
        "- SUBHEADING: the GROUNDED payoff — one short sentence (<=12 words), "
        "  sentence case, naming the concrete stories inside so the reader knows "
        "  the click pays off. e.g. 'Meta brain typing, the open-source debate, "
        "  and atom-scale science.' Zero hype: this line delivers the specifics "
        "  (the names, the facts) the title deliberately held back.",
    ]
    if guidance and guidance.strip():
        lines += [
            "",
            "IMPORTANT — the user wants the cover to follow this direction "
            "(honor it while keeping the SEO rules above):",
            f"  \"{guidance.strip()}\"",
        ]
    lines += [
        "",
        NO_EM_DASH_RULE,
        "",
        "Reply with EXACTLY two lines and nothing else:",
        "TITLE: <the all-caps title>",
        "SUBHEADING: <the subheading sentence>",
    ]
    return "\n".join(lines)


def _parse_cover(raw: str) -> dict:
    """Pull TITLE/SUBHEADING out of the model reply; tolerant of stray lines."""
    title, subtitle = "", ""
    for ln in raw.splitlines():
        s = ln.strip().strip("*").strip()
        low = s.lower()
        if low.startswith("title:"):
            title = s.split(":", 1)[1].strip().strip('"').strip()
        elif low.startswith("subheading:") or low.startswith("subtitle:"):
            subtitle = s.split(":", 1)[1].strip().strip('"').strip()
    return {"title": strip_em_dashes(title.upper()) if title else "",
            "subtitle": strip_em_dashes(subtitle)}


def generate_cover(slides: list[dict], guidance: str | None = None) -> dict:
    """Return {'title': ..., 'subtitle': ...} for the carousel cover, generated
    from the slide content and optional user guidance. Returns empty strings on
    failure so the caller can keep whatever it already had."""
    prompt = _build_cover_prompt(slides, guidance)
    try:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if api_key:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            resp = client.messages.create(
                model=_API_MODEL,
                max_tokens=120,
                messages=[{"role": "user", "content": prompt}],
            )
            text = "".join(b.text for b in resp.content
                           if getattr(b, "type", "") == "text").strip()
            return _parse_cover(text)
        result = subprocess.run(
            ["claude", "-p", *cli_model_args(), prompt], capture_output=True, text=True, timeout=60,
        )
        if result.returncode == 0 and result.stdout.strip():
            return _parse_cover(result.stdout)
    except Exception:  # noqa: BLE001 — never kill the caller
        pass
    return {"title": "", "subtitle": ""}


def _build_slide_prompt(slide: dict, *, cover_title: str = "",
                        siblings: list[str] | None = None,
                        guidance: str | None = None) -> str:
    """Prompt Claude to rewrite ONE carousel slide's heading + body, using the
    slide's current text (+ cover title and sibling headings for context) and
    optional free-text guidance describing the tone/angle the user wants."""
    body = slide.get("body")
    if isinstance(body, list):
        body = " ".join(body)
    lines = [
        "You are rewriting ONE slide of an Instagram carousel for BinaryFeed — a "
        "channel posting share-worthy AI & tech news for a smart but "
        "NON-TECHNICAL audience. The channel's formula: the HEADING raises a "
        "question (hooky but credible, entity-first), the BODY answers it with a "
        "concrete fact the reader can repeat to a friend.",
        "",
    ]
    if cover_title:
        lines.append(f"Carousel cover title: {cover_title}")
    if siblings:
        lines.append("Other slides in this carousel (for context, do NOT rewrite "
                     "these): " + "; ".join(s for s in siblings if s))
    lines += [
        "",
        "The slide to rewrite, as it stands now:",
        f"  HEADING: {slide.get('title','')}",
        f"  BODY: {body or ''}",
        "",
        "Rewrite it to be clearer and more scroll-stopping while staying TRUE to "
        "the same story (do not invent facts not implied by the current text):",
        "- HEADING: <=8 words, hooky but CREDIBLE. Lead with the named "
        "  company/product/person and open a NARROW curiosity gap — hint at the "
        "  stakes or the surprising angle, hold back the resolution. Specificity "
        "  is the hook: a concrete claim the body proves beats a vague tease. "
        "  Good: 'ANTHROPIC'S CLAUDE NOW USES YOUR COMPUTER', 'FIGURE'S ROBOT "
        "  LEARNED TO FOLD LAUNDRY'. Title case or all-caps; match the cover's "
        "  energy. No teaser shapes, no hype adjectives, never over-promise.",
        "- BODY: the GROUNDED payoff — 1-2 short plain-language sentences that "
        "  CLOSE the gap the heading opened: the concrete fact it held back (the "
        "  number, the named result, the mechanism) and why a normal person "
        "  should care. Name the real entity. No hype words; if the sentence "
        "  could sit under any other story, it's too vague — add the real detail.",
    ]
    if guidance and guidance.strip():
        lines += [
            "",
            "IMPORTANT — the user wants this slide to follow this direction "
            "(honor it while keeping the rules above):",
            f"  \"{guidance.strip()}\"",
        ]
    lines += [
        "",
        NO_EM_DASH_RULE,
        "",
        "Reply with EXACTLY two lines and nothing else:",
        "HEADING: <the heading>",
        "BODY: <the body sentence(s)>",
    ]
    return "\n".join(lines)


def _parse_slide(raw: str) -> dict:
    """Pull HEADING/BODY out of the model reply; tolerant of stray lines."""
    title, body = "", ""
    for ln in raw.splitlines():
        s = ln.strip().strip("*").strip()
        low = s.lower()
        if low.startswith("heading:") or low.startswith("title:"):
            title = s.split(":", 1)[1].strip().strip('"').strip()
        elif low.startswith("body:"):
            body = s.split(":", 1)[1].strip().strip('"').strip()
    return {"title": strip_em_dashes(title), "body": strip_em_dashes(body)}


def generate_slide(slide: dict, *, cover_title: str = "",
                   siblings: list[str] | None = None,
                   guidance: str | None = None) -> dict:
    """Return {'title': ..., 'body': ...} — a rewritten version of one carousel
    slide's heading + body, steered by optional user guidance. Returns empty
    strings on failure so the caller can keep whatever it already had."""
    prompt = _build_slide_prompt(slide, cover_title=cover_title,
                                 siblings=siblings, guidance=guidance)
    try:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if api_key:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            resp = client.messages.create(
                model=_API_MODEL,
                max_tokens=200,
                messages=[{"role": "user", "content": prompt}],
            )
            text = "".join(b.text for b in resp.content
                           if getattr(b, "type", "") == "text").strip()
            return _parse_slide(text)
        result = subprocess.run(
            ["claude", "-p", *cli_model_args(), prompt], capture_output=True, text=True, timeout=60,
        )
        if result.returncode == 0 and result.stdout.strip():
            return _parse_slide(result.stdout)
    except Exception:  # noqa: BLE001 — never kill the caller
        pass
    return {"title": "", "body": ""}


def _build_reel_prompt(slide: dict, guidance: str | None = None) -> str:
    """Prompt Claude to rewrite ONE slide's heading + body as an Instagram REEL.

    A reel is a single vertical video, watched (not swiped), so the copy is even
    LIGHTER than a carousel slide: a short hooky heading and one punchy line that
    a viewer reads in a glance. Steered by optional free-text `guidance`."""
    body = slide.get("body")
    if isinstance(body, list):
        body = " ".join(body)
    lines = [
        "You are writing the on-screen text for an Instagram REEL (a single "
        "vertical video) for BinaryFeed — a channel posting share-worthy AI & "
        "tech news for a smart but NON-TECHNICAL audience. Informative and "
        "genuinely interested, never hypey (no 'insane', 'mind-blowing', "
        "'game-changing').",
        "",
        "A reel is WATCHED, not swiped — so the text must be LIGHT and instantly "
        "readable: less text than a carousel slide, front-loaded to hook a "
        "scrolling viewer in the first second.",
        "",
        "The story, as it stands now:",
        f"  HEADING: {slide.get('title','')}",
        f"  BODY: {body or ''}",
        "",
        "Rewrite it for a reel, staying TRUE to the same story (do not invent "
        "facts not implied by the current text):",
        *_REEL_HEADING_BODY_RULES,
    ]
    if guidance and guidance.strip():
        lines += [
            "",
            "IMPORTANT — the user wants this reel to follow this direction "
            "(honor it while keeping the rules above):",
            f"  \"{guidance.strip()}\"",
        ]
    lines += [
        "",
        NO_EM_DASH_RULE,
        "",
        "Reply with EXACTLY two lines and nothing else:",
        "HEADING: <the heading>",
        "BODY: <the one-sentence body>",
    ]
    return "\n".join(lines)


def generate_reel(slide: dict, guidance: str | None = None) -> dict:
    """Return {'title': ..., 'body': ...} — a lighter, reel-optimized rewrite of
    one slide's heading + body, steered by optional user guidance. Returns empty
    strings on failure so the caller can keep whatever it already had. Reuses the
    slide-reply parser (same HEADING/BODY shape)."""
    prompt = _build_reel_prompt(slide, guidance)
    try:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if api_key:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            resp = client.messages.create(
                model=_API_MODEL,
                max_tokens=200,
                messages=[{"role": "user", "content": prompt}],
            )
            text = "".join(b.text for b in resp.content
                           if getattr(b, "type", "") == "text").strip()
            return _parse_slide(text)
        result = subprocess.run(
            ["claude", "-p", *cli_model_args(), prompt], capture_output=True, text=True, timeout=60,
        )
        if result.returncode == 0 and result.stdout.strip():
            return _parse_slide(result.stdout)
    except Exception:  # noqa: BLE001 — never kill the caller
        pass
    return {"title": "", "body": ""}


def _build_linkedin_prompt(title: str, slides: list[dict]) -> str:
    """Prompt for the LinkedIn post copy that accompanies the PDF document post.

    LinkedIn is the OPPOSITE of the Instagram playbook: its feed ranker
    semantically penalizes engagement bait, hashtags are nearly dead as a
    ranking signal, and document posts reach best with a SHORT caption (the
    slides carry the content). The post is published from a personal profile,
    so the voice is a first-person analyst, not a branded channel."""
    lines = [
        "You are writing the LinkedIn post text that accompanies a PDF document "
        "post (a swipeable carousel of AI & tech news slides). It is published "
        "from a PERSONAL profile, so write as a sharp, curious individual "
        "analyst sharing news they find genuinely interesting. Never sound "
        "like a brand account.",
        "",
        f"Carousel title: {title}",
        "",
        "Stories in the carousel:",
    ]
    for i, s in enumerate(slides, 1):
        body = s.get("body")
        if isinstance(body, list):
            body = " ".join(body)
        lines.append(f"{i}. {s.get('title','')} — {body or ''}".strip())
    lines += [
        "",
        "LinkedIn's ranking PENALIZES engagement bait, so the rules are the "
        "opposite of Instagram clickbait. Follow ALL of these:",
        "",
        "1. HOOK (line 1): a literally-true, specific, value-first claim from "
        "   the strongest story — lead with a hard number or named entity when "
        "   possible ('OpenAI just cut inference costs 80%.'). Under ~60 chars "
        "   ideally; everything important within the first 140 chars (the "
        "   mobile fold). NO all-caps, NO 'you won't believe', NO hype words.",
        "2. KEEP IT SHORT: the slides carry the content. 1-3 short lines total "
        "   after the hook, max. Plain sentences, one per line, no walls of text.",
        "3. QUESTION CTA (last text line): exactly ONE specific, low-effort "
        "   question inviting a comment ('Which of these actually matters for "
        "   your work?'). Never 'follow for more', never 'link in bio'.",
        "4. HASHTAGS: at most 3, on the final line, generic labels only "
        "   (e.g. #AI #TechNews #ArtificialIntelligence). No hashtag walls.",
        "5. NO LINKS anywhere in the post text. If a source matters, plain "
        "   text like 'Source: The Verge' is fine.",
        "6. Emojis: at most 1, only if it genuinely helps. Default to none.",
        "",
        "Output ONLY the post text, no preamble, no explanation, no markdown "
        "headers.",
        "",
        NO_EM_DASH_RULE,
    ]
    return "\n".join(lines)


def _fallback_linkedin(title: str, slides: list[dict]) -> str:
    heads = [s.get("title", "").strip() for s in slides if s.get("title")]
    first = heads[0] if heads else title
    return (
        f"{first}\n\n"
        f"Full breakdown in the slides.\n\n"
        f"Which of these matters most to you?\n\n"
        f"#AI #TechNews"
    )


def generate_linkedin_caption(title: str, slides: list[dict]) -> str:
    """Return the LinkedIn post copy for a carousel published as a PDF document
    post. Falls back to a simple template on any failure (never raises)."""
    prompt = _build_linkedin_prompt(title, slides)
    try:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if api_key:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            resp = client.messages.create(
                model=_API_MODEL,
                max_tokens=400,
                messages=[{"role": "user", "content": prompt}],
            )
            text = "".join(b.text for b in resp.content
                           if getattr(b, "type", "") == "text").strip()
            return (strip_em_dashes(_strip_caption_preamble(text))
                    or _fallback_linkedin(title, slides))
        result = subprocess.run(
            ["claude", "-p", *cli_model_args(), prompt], capture_output=True, text=True, timeout=60,
        )
        if result.returncode == 0 and result.stdout.strip():
            return strip_em_dashes(_strip_caption_preamble(result.stdout.strip()))
    except Exception:  # noqa: BLE001 — never kill the caller
        pass
    return _fallback_linkedin(title, slides)


def write_caption_md(out_dir: Path, title: str, slides: list[dict],
                     platform: str = "instagram") -> Path:
    """Generate the platform's caption and write it out. Returns the path.

    instagram → out_dir/caption.md (unchanged legacy behavior)
    linkedin  → out_dir/linkedin/post.md (the PDF document post's copy)
    """
    if platform == "linkedin":
        caption = generate_linkedin_caption(title, slides)
        p = out_dir / "linkedin" / "post.md"
        p.parent.mkdir(parents=True, exist_ok=True)
    else:
        caption = generate_caption(title, slides)
        p = out_dir / "caption.md"
    p.write_text(caption, encoding="utf-8")
    return p

#!/usr/bin/env python3
"""
run_batch.py — One command: discover top Reddit posts → enrich → produce a grouped carousel.

Scrapes subreddits, ranks by niche-relevance (using channel.yaml as the rubric),
enriches the top N posts (screenshot + media download + AI-drafted heading/body),
then renders a single multi-slide carousel (branded cover + one slide per post).
No TTS, no voiceover — just the scraped media in branded slides.

Output: output/batch/<date>/ containing:
    - group_config.yaml    (the generated manifest; editable in the dashboard UI)
    - cover.png            (themed cover slide)
    - slide_2.mp4/.png … (one per news item — video if source has video, image otherwise)

Usage:
    .venv/bin/python scripts/run_batch.py
    .venv/bin/python scripts/run_batch.py --top 5 --title "TOP 5 AI NEWS THIS WEEK"
    .venv/bin/python scripts/run_batch.py --top 3 --subreddits r/LocalLLaMA,r/singularity
    .venv/bin/python scripts/run_batch.py --ratio portrait

Work backward from an idea (theme-filtered roundup): instead of ranking by the
standing channel.yaml niche, rank the scraped pool by fit to a topic you supply.
    .venv/bin/python scripts/run_batch.py --theme "top AI usages in game dev"
    .venv/bin/python scripts/run_batch.py --theme "best new AI tools" --rss --top 5
The cover headline defaults to the theme (override with --title). Results are
bounded by what's actually been posted recently — widen --subreddits / add --rss
for evergreen themes.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import traceback
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.pipeline import engine
from scripts.pipeline.sources import discover

DEFAULT_SUBREDDITS = [
    "LocalLLaMA",
    "MachineLearning",
    "artificial",
    "singularity",
    "StableDiffusion",
]

PYTHON = str(REPO / ".venv" / "bin" / "python")
GROUPED_CAROUSEL = REPO / "scripts" / "make_grouped_carousel.py"


def _report(stage: str, message: str, pct=None) -> None:
    pct_str = f" ({pct:.0%})" if pct is not None else ""
    print(f"  [{stage}] {message}{pct_str}", file=sys.stderr)


def _generate_title(post_titles: list[str]) -> str:
    """Ask Claude to write a short, punchy carousel cover headline based on
    the posts being featured. Falls back to a generic title on failure."""
    fallback = f"TOP {len(post_titles)} AI NEWS"
    prompt = (
        "Posts featured in an Instagram carousel:\n\n"
        + "\n".join(f"- {t}" for t in post_titles)
        + "\n\nWrite the carousel COVER headline. This is the single most important "
        "line for Instagram search — Instagram indexes it, and people find the post "
        "by typing keywords and brand/company names. So:\n"
        "- LEAD WITH KEYWORDS people actually search: 'AI', plus the biggest named "
        "entity in the posts above (a company, lab, product, or person) when one "
        "stands out.\n"
        "- Good shapes: 'AI BREAKTHROUGHS THIS WEEK', 'META, GOOGLE & OPENAI THIS "
        "WEEK', 'THIS WEEK IN AI'.\n"
        "- Do NOT write a poetic or abstract line (e.g. 'HUMANITY DECODES AND "
        "BUILDS') — it has zero search value.\n"
        "Reply with ONLY a 3-7 word ALL-CAPS headline, no quotes, no preamble, no "
        "explanation, nothing but the headline itself on a single line."
    )

    def _clean(raw: str) -> str:
        # Take the last non-empty line (CLIs sometimes prepend a preamble), strip
        # quotes/markdown. Reject anything that looks like the model echoing the
        # instruction rather than answering it.
        lines = [ln.strip().strip('"').strip("*").strip() for ln in raw.splitlines() if ln.strip()]
        if not lines:
            return ""
        cand = lines[-1]
        low = cand.lower()
        bad = ("headline", "all-caps", "all caps", "i'll ", "i will ", "here", "theme")
        if len(cand) > 70 or len(cand.split()) > 9 or any(b in low for b in bad):
            return ""
        return cand.upper()

    try:
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        if api_key:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
            resp = client.messages.create(
                model="claude-sonnet-4-20250514",
                max_tokens=50,
                messages=[{"role": "user", "content": prompt}],
            )
            return _clean(resp.content[0].text) or fallback
        else:
            result = subprocess.run(
                ["claude", "-p"], input=prompt,
                capture_output=True, text=True, timeout=30,
            )
            if result.returncode == 0 and result.stdout.strip():
                return _clean(result.stdout) or fallback
    except Exception as e:
        print(f"  [title] AI title generation failed: {e}", file=sys.stderr)
    return fallback


def _today() -> str:
    return dt.date.today().isoformat()


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Discover top AI news → produce one grouped carousel (no TTS).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--top", type=int, default=5,
                    help="Number of top posts to include as slides (default: 5)")
    ap.add_argument("--title", default=None,
                    help="Cover headline (default: 'TOP <N> AI NEWS')")
    ap.add_argument("--subreddits", default=None,
                    help="Comma-separated subreddit list (default: 5 AI subs)")
    ap.add_argument("--theme", default=None,
                    help="Work backward from an idea: rank the scraped pool by fit "
                         "to THIS topic (e.g. \"top AI usages in game dev\") instead "
                         "of the channel.yaml niche. Becomes the cover title unless "
                         "--title is given.")
    ap.add_argument("--rss", action="store_true",
                    help="Also include the latest X/Twitter + arXiv + HF feed from "
                         "data/raw/*.jsonl (run ./scripts/ingest.sh first to refresh it). "
                         "Tweets are screenshotted and framed as carousel slides.")
    ap.add_argument("--no-reddit", action="store_true",
                    help="Skip the Reddit scrape (use with --rss for an X-only batch).")
    ap.add_argument("--ratio", default="square",
                    help="Carousel ratio: square | portrait | vertical (default: square)")
    ap.add_argument("--output", type=Path, default=None,
                    help="Output directory (default: output/batch/<date>)")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    subs = [] if args.no_reddit else (
        [s.strip().replace("r/", "") for s in args.subreddits.split(",") if s.strip()]
        if args.subreddits else DEFAULT_SUBREDDITS
    )
    out_dir = (args.output or REPO / "output" / "batch" / _today()).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------
    # Step 1: Discover
    # ---------------------------------------------------------------
    theme = (args.theme or "").strip() or None
    src_desc = []
    if subs:
        src_desc.append(f"{len(subs)} subreddits")
    if args.rss:
        src_desc.append("X/arXiv/HF feed (data/raw)")
    print(f"\n{'='*60}", file=sys.stderr)
    print(f"  STEP 1: Discovering across {', '.join(src_desc) or 'no sources'}…", file=sys.stderr)
    if theme:
        print(f"  THEME: ranking by fit to \"{theme}\"", file=sys.stderr)
    print(f"{'='*60}\n", file=sys.stderr)

    pool = discover(
        {"reddit_subs": subs, "rss_feeds": bool(args.rss), "pasted_url": None,
         "theme": theme},
        _report,
    )
    if not pool:
        print("\n  No candidates found. Exiting.", file=sys.stderr)
        return 1

    chosen = pool[: args.top]
    print(f"\n  Found {len(pool)} candidates. Using top {len(chosen)}:", file=sys.stderr)
    for i, c in enumerate(chosen, 1):
        media = c.get("media_type", "none")
        print(f"   {i}. [{media:5}] {(c.get('title') or '')[:64]}", file=sys.stderr)

    # ---------------------------------------------------------------
    # Step 2: Enrich each candidate
    # ---------------------------------------------------------------
    print(f"\n{'='*60}", file=sys.stderr)
    print(f"  STEP 2: Enriching {len(chosen)} posts…", file=sys.stderr)
    print(f"{'='*60}\n", file=sys.stderr)

    enriched = []
    for i, cand in enumerate(chosen, 1):
        title_short = (cand.get("title") or "")[:50]
        print(f"\n  [{i}/{len(chosen)}] Enriching: {title_short}", file=sys.stderr)
        try:
            engine.enrich(cand, "carousel", _report)
            enriched.append(cand)
        except Exception as e:
            print(f"    FAILED: {e}", file=sys.stderr)
            traceback.print_exc()

    if not enriched:
        print("\n  All enrichments failed. Exiting.", file=sys.stderr)
        return 1

    # ---------------------------------------------------------------
    # Step 3: Generate title + build YAML manifest
    # ---------------------------------------------------------------
    print(f"\n{'='*60}", file=sys.stderr)
    print(f"  STEP 3: Generating carousel manifest…", file=sys.stderr)
    print(f"{'='*60}\n", file=sys.stderr)

    if args.title:
        title = args.title
    elif theme:
        # a themed roundup announces its theme on the cover
        title = theme.upper()
        print(f"  Title (from theme): {title}", file=sys.stderr)
    else:
        post_titles = [(e.get("title") or "")[:80] for e in enriched]
        print(f"  Generating cover headline from {len(post_titles)} posts…", file=sys.stderr)
        title = _generate_title(post_titles)
        print(f"  Title: {title}", file=sys.stderr)

    slides = []
    for m in enriched:
        media = m.get("media_path") or m.get("screenshot")
        if not media or not Path(media).exists():
            print(f"    Skipping (no media): {m.get('title', '')[:40]}", file=sys.stderr)
            continue
        draft = m.get("draft") or {}
        slide_title = (draft.get("headline") or m.get("title") or "").strip()
        bullets = draft.get("body_bullets") or []
        body = " ".join(str(b).strip() for b in bullets[:3] if str(b).strip())
        slides.append({
            "media": str(media),
            "title": slide_title,
            "body": body,
            "category": (draft.get("category") or "").strip(),
            "fit": "auto",
        })

    if not slides:
        print("\n  No slides with usable media. Exiting.", file=sys.stderr)
        return 1

    # Cover category: the most common category across the chosen slides (a
    # roundup of mostly-research posts reads "RESEARCH"; mixed → "AI NEWS").
    cats = [s["category"] for s in slides if s.get("category")]
    cover_category = max(set(cats), key=cats.count) if cats else "AI NEWS"

    config = {
        "title": title,
        "category": cover_category,
        "ratio": args.ratio,
        "output": str(out_dir),
        "music": "",
        "brand": {
            "name": "BinaryFeed",
            "handle": "@binaryfeed",
            "accent_color": "#E91E63",
        },
        "slides": slides,
        # cover subheading — the dashboard's grouped editor reads this.
        "hook": "The stories everyone in AI is talking about.",
    }

    # Write the manifest as group_config.yaml: this is the filename the dashboard's
    # grouped-carousel editor (edit text / reorder / replace media / re-render) keys
    # off, so batches produced here are editable in the UI with no extra step.
    config_path = out_dir / "group_config.yaml"
    config_path.write_text(yaml.dump(config, default_flow_style=False), encoding="utf-8")
    print(f"  Manifest written: {config_path}", file=sys.stderr)
    print(f"  Slides: {len(slides)} ({title})", file=sys.stderr)

    # ---------------------------------------------------------------
    # Step 4: Render the grouped carousel
    # ---------------------------------------------------------------
    print(f"\n{'='*60}", file=sys.stderr)
    print(f"  STEP 4: Rendering grouped carousel…", file=sys.stderr)
    print(f"{'='*60}\n", file=sys.stderr)

    cmd = [PYTHON, str(GROUPED_CAROUSEL),
           "--config", str(config_path),
           "--output", str(out_dir)]
    print(f"  $ {' '.join(cmd)}", file=sys.stderr)

    result = subprocess.run(cmd, cwd=str(REPO))
    if result.returncode != 0:
        print(f"\n  make_grouped_carousel.py failed (exit {result.returncode})", file=sys.stderr)
        return 1

    # ---------------------------------------------------------------
    # Done
    # ---------------------------------------------------------------
    print(f"\n{'='*60}", file=sys.stderr)
    print(f"  DONE", file=sys.stderr)
    print(f"{'='*60}", file=sys.stderr)
    print(f"\n  Output: {out_dir}", file=sys.stderr)
    print(f"  Manifest: {config_path}", file=sys.stderr)
    produced = list(out_dir.glob("cover.*")) + sorted(out_dir.glob("slide_*"))
    for p in produced:
        size = p.stat().st_size / (1024 * 1024)
        print(f"    {p.name} ({size:.1f} MB)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

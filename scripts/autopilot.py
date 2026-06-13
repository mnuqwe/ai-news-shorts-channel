#!/usr/bin/env python3
"""
autopilot.py — Interactive content discovery → review → production pipeline.

Flow:
  1. DISCOVER  — scrape configured subreddits for top posts (via Playwright)
  2. PRESENT   — rank and show candidates; human picks one
  3. DECIDE    — human chooses output format (carousel / video) + params
  4. ENRICH    — AI gathers extra context, drafts viral angles, writes copy
  5. PRODUCE   — generate the final media (carousel slides or video)

Usage:
    .venv/bin/python scripts/autopilot.py
    .venv/bin/python scripts/autopilot.py --subreddits "LocalLLaMA,MachineLearning"
    .venv/bin/python scripts/autopilot.py --limit 10
    .venv/bin/python scripts/autopilot.py --skip-discover --post-url "https://reddit.com/r/..."
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import textwrap
import time
import yaml
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from fetch_reddit import fetch_post_playwright, download_file, download_video_ytdlp

log = logging.getLogger("autopilot")

DEFAULT_SUBREDDITS = [
    "LocalLLaMA",
    "MachineLearning",
    "artificial",
    "singularity",
    "StableDiffusion",
]

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


# ---------------------------------------------------------------------------
# Stage 1: DISCOVER
# ---------------------------------------------------------------------------

def discover_posts(subreddits: list[str], limit: int = 10) -> list[dict[str, Any]]:
    """Scrape hot posts from configured subreddits using Playwright."""
    from playwright.sync_api import sync_playwright

    all_posts: list[dict[str, Any]] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(user_agent=USER_AGENT)

        for sub in subreddits:
            url = f"https://www.reddit.com/r/{sub}/hot/"
            log.info("Scanning r/%s ...", sub)
            page = ctx.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=20000)
                page.wait_for_timeout(3000)
                html = page.content()
            except Exception as e:
                log.warning("Failed to load r/%s: %s", sub, e)
                page.close()
                continue

            import re
            tags = re.findall(r"<shreddit-post[^>]+>", html)

            for tag in tags[:limit]:
                attrs = dict(re.findall(r'([\w-]+)="([^"]*?)"', tag))
                title = attrs.get("post-title", "")
                if not title:
                    continue

                score = int(attrs.get("score", "0") or "0")
                comments = int(attrs.get("comment-count", "0") or "0")
                post_type = attrs.get("post-type", "")
                permalink = attrs.get("permalink", "")
                content_href = attrs.get("content-href", "")
                is_video = "is-video-post" in tag or post_type == "video"

                all_posts.append({
                    "title": title,
                    "subreddit": sub,
                    "author": attrs.get("author", ""),
                    "score": score,
                    "num_comments": comments,
                    "post_type": post_type,
                    "is_video": is_video,
                    "permalink": permalink,
                    "content_href": content_href,
                    "url": f"https://www.reddit.com{permalink}" if permalink else "",
                    "engagement": score + comments * 3,
                })

            page.close()
            time.sleep(1)

        browser.close()

    all_posts.sort(key=lambda p: p["engagement"], reverse=True)
    return all_posts


# ---------------------------------------------------------------------------
# Stage 2: PRESENT — show ranked candidates, user picks
# ---------------------------------------------------------------------------

def present_candidates(posts: list[dict[str, Any]], top_n: int = 15) -> dict[str, Any] | None:
    """Display ranked posts and let the user pick one."""
    shown = posts[:top_n]
    if not shown:
        print("\n  No posts found. Try different subreddits or check your network.\n")
        return None

    print(f"\n{'='*70}")
    print(f"  {'#':<4} {'Score':<7} {'Type':<8} {'Subreddit':<18} Title")
    print(f"{'='*70}")

    for i, post in enumerate(shown, 1):
        ptype = post["post_type"] or "text"
        if post["is_video"]:
            ptype = "VIDEO"
        title_short = post["title"][:50] + ("..." if len(post["title"]) > 50 else "")
        print(f"  {i:<4} ↑{post['score']:<5} {ptype:<8} r/{post['subreddit']:<15} {title_short}")

    print(f"{'='*70}")
    print()

    while True:
        choice = input("  Pick a post number (or 'q' to quit): ").strip()
        if choice.lower() in ("q", "quit", "exit"):
            return None
        try:
            idx = int(choice) - 1
            if 0 <= idx < len(shown):
                return shown[idx]
            print(f"  Please enter 1-{len(shown)}")
        except ValueError:
            print("  Enter a number or 'q'")


# ---------------------------------------------------------------------------
# Stage 3: DECIDE — format + parameters
# ---------------------------------------------------------------------------

def decide_format() -> dict[str, Any]:
    """Ask user what they want to produce."""
    print("\n  What do you want to create?")
    print("    1. Carousel (Instagram swipeable slides)")
    print("    2. Short video (vertical reel / TikTok)")
    print()

    while True:
        choice = input("  Format [1/2]: ").strip()
        if choice == "1":
            fmt = "carousel"
            break
        elif choice == "2":
            fmt = "video"
            break
        print("  Enter 1 or 2")

    params: dict[str, Any] = {"format": fmt}

    if fmt == "carousel":
        while True:
            n = input("  Number of slides (3-10, default 5): ").strip() or "5"
            try:
                n_int = int(n)
                if 3 <= n_int <= 10:
                    params["num_slides"] = n_int
                    break
                print("  Must be 3-10")
            except ValueError:
                print("  Enter a number")

        ratio = input("  Aspect ratio [square/portrait/vertical] (default: square): ").strip() or "square"
        params["ratio"] = ratio

    elif fmt == "video":
        dur = input("  Target duration in seconds (default 35): ").strip() or "35"
        params["duration"] = int(dur)

    brand = input("  Brand name (default: Evolving AI): ").strip() or "Evolving AI"
    params["brand_name"] = brand

    accent = input("  Accent color hex (default: #2e7d5b): ").strip() or "#2e7d5b"
    params["accent_color"] = accent

    return params


# ---------------------------------------------------------------------------
# Stage 4: ENRICH — fetch full post data + AI-draft content
# ---------------------------------------------------------------------------

def enrich_post(post: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """Fetch full post data, download media, then AI-draft the content."""
    url = post["url"]
    post_id = url.rstrip("/").split("/")[-1] if "/comments/" not in url else \
        url.rstrip("/").split("/")[url.rstrip("/").split("/").index("comments") + 1]

    # Extract post_id from permalink
    parts = post.get("permalink", "").rstrip("/").split("/")
    try:
        idx = parts.index("comments")
        post_id = parts[idx + 1]
    except (ValueError, IndexError):
        post_id = "unknown"

    output_dir = REPO_ROOT / "output" / "autopilot" / post_id
    output_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n  Fetching full post data...")
    full_post = fetch_post_playwright(url)
    if not full_post:
        log.error("Failed to fetch post")
        sys.exit(1)

    # Handle video flag
    screenshot_bytes = full_post.pop("_screenshot_bytes", None)
    if screenshot_bytes:
        ss_path = output_dir / "screenshot.png"
        ss_path.write_bytes(screenshot_bytes)
        full_post["screenshot"] = str(ss_path)

    # Download media
    media_dir = output_dir / "media"
    media_dir.mkdir(exist_ok=True)
    media_files: list[Path] = []

    if full_post.get("is_video"):
        print("  Post contains VIDEO.")
        vid_url = f"https://www.reddit.com{full_post.get('permalink', '')}"
        result = download_video_ytdlp(vid_url, media_dir)
        if result:
            media_files.append(result)
            print(f"  Downloaded video → {result.name}")
        else:
            print("  ⚠ VIDEO DOWNLOAD FAILED — flagging for manual review")
            full_post["video_download_failed"] = True

    elif full_post.get("is_gallery") and full_post.get("gallery_urls"):
        for i, img_url in enumerate(full_post["gallery_urls"], 1):
            ext = Path(img_url.split("?")[0]).suffix or ".jpg"
            dest = media_dir / f"{i:02d}{ext}"
            try:
                download_file(img_url, dest)
                media_files.append(dest)
            except Exception as e:
                log.warning("Gallery image %d failed: %s", i, e)

    elif full_post.get("media_url"):
        img_url = full_post["media_url"]
        ext = Path(img_url.split("?")[0]).suffix or ".jpg"
        dest = media_dir / f"01{ext}"
        try:
            download_file(img_url, dest)
            media_files.append(dest)
        except Exception as e:
            log.warning("Image download failed: %s", e)

    full_post["media_files"] = [str(f) for f in media_files]
    full_post["output_dir"] = str(output_dir)

    # Save raw post data
    (output_dir / "post.json").write_text(
        json.dumps(full_post, indent=2, ensure_ascii=False)
    )

    # AI enrichment — draft carousel/video content
    print("  Generating AI draft...")
    enriched = ai_enrich(full_post, params)
    full_post["ai_draft"] = enriched

    (output_dir / "enriched.json").write_text(
        json.dumps(full_post, indent=2, ensure_ascii=False)
    )

    return full_post


def ai_enrich(post: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    """Use Claude to draft content optimized for the chosen format."""
    from auto_draft import draft_from_topic

    topic = post.get("title", "")
    text = post.get("selftext", "")
    context_parts = [f"Reddit post from r/{post.get('subreddit', '?')}"]
    if post.get("score"):
        context_parts.append(f"Score: {post['score']} upvotes")
    if post.get("num_comments"):
        context_parts.append(f"Comments: {post['num_comments']}")

    # Build richer topic description
    full_topic = f"{topic}\n\nContext: {', '.join(context_parts)}"
    if text:
        full_topic += f"\n\nPost body:\n{text[:2000]}"

    if params["format"] == "carousel":
        full_topic += f"\n\nTarget: Instagram carousel with {params.get('num_slides', 5)} slides."
        full_topic += "\nMake it viral-ready: punchy hook, clear value per slide, strong CTA."

    try:
        draft = draft_from_topic(full_topic, text)
        return draft
    except Exception as e:
        log.warning("AI draft failed: %s", e)
        return {"error": str(e), "hook": topic[:60], "headline": topic[:30]}


# ---------------------------------------------------------------------------
# Stage 5: PRODUCE — generate final media
# ---------------------------------------------------------------------------

def produce_carousel(post: dict[str, Any], params: dict[str, Any]) -> Path:
    """Generate carousel slides using make_carousel.py."""
    output_dir = Path(post["output_dir"])
    slides_dir = output_dir / "slides"
    slides_dir.mkdir(exist_ok=True)

    draft = post.get("ai_draft", {})
    media_files = [Path(f) for f in post.get("media_files", [])]
    num_slides = params.get("num_slides", 5)

    # Determine cover media
    cover_media = None
    if media_files:
        cover_media = media_files[0]
    elif post.get("screenshot"):
        cover_media = Path(post["screenshot"])

    if not cover_media:
        print("  ⚠ No media available for cover. Using screenshot fallback.")
        # Take a screenshot of the post URL as fallback
        from fetch_reddit import fetch_post_playwright
        # screenshot is already captured above

    # Copy cover media to slides dir as 01.*
    if cover_media and cover_media.exists():
        ext = cover_media.suffix
        shutil.copyfile(cover_media, slides_dir / f"01{ext}")

    # Build cover config YAML
    brand = {
        "name": params.get("brand_name", "Evolving AI"),
        "accent_color": params.get("accent_color", "#2e7d5b"),
    }

    headline = draft.get("hook", post.get("title", "")[:80])
    if not headline:
        headline = post.get("title", "BREAKING NEWS")[:80]

    cover_config = {
        "slides_dir": str(slides_dir),
        "duration": 8,
        "mode": "static",
        "ratio": params.get("ratio", "square"),
        "brand": brand,
        "cover": {
            "headline": headline.upper(),
            "hook": "SWIPE FOR MORE →",
        },
    }

    cover_yaml_path = output_dir / "cover.yaml"
    cover_yaml_path.write_text(yaml.dump(cover_config, default_flow_style=False))

    # Generate cover
    print(f"\n  Generating cover slide...")
    cmd = [
        sys.executable, str(REPO_ROOT / "scripts" / "make_carousel.py"),
        "--config", str(cover_yaml_path),
        "--static",
        "--output", str(output_dir / "cover_output"),
    ]
    ratio_arg = params.get("ratio", "square")
    if ratio_arg:
        cmd.extend(["--ratio", ratio_arg])

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        log.warning("Cover generation failed: %s", result.stderr[-500:])
        print(f"  ⚠ Cover generation had issues. Check logs.")
    else:
        print(f"  Cover generated.")

    # Generate inner slides (one per body bullet)
    bullets = draft.get("body_bullets", [])
    for i, bullet in enumerate(bullets[:num_slides - 2], 2):
        slide_config = {
            "kind": "slide",
            "slides_dir": str(slides_dir),
            "duration": 5,
            "ratio": params.get("ratio", "square"),
            "brand": {
                **brand,
                "handle": "@evolving.ai",
                "verified": True,
            },
            "slide": {
                "body": [bullet],
            },
        }
        slide_yaml_path = output_dir / f"slide_{i:02d}.yaml"
        slide_yaml_path.write_text(yaml.dump(slide_config, default_flow_style=False))

        print(f"  Generating slide {i}...")
        cmd = [
            sys.executable, str(REPO_ROOT / "scripts" / "make_carousel.py"),
            "--config", str(slide_yaml_path),
            "--slide",
            "--output", str(output_dir / f"slide_{i:02d}_output"),
        ]
        if ratio_arg:
            cmd.extend(["--ratio", ratio_arg])
        subprocess.run(cmd, capture_output=True, text=True)

    # Generate CTA slide
    cta_text = draft.get("cta", "Follow for more AI news!")
    cta_config = {
        "kind": "slide",
        "slides_dir": str(slides_dir),
        "duration": 5,
        "ratio": params.get("ratio", "square"),
        "brand": {
            **brand,
            "handle": "@evolving.ai",
            "verified": True,
        },
        "slide": {
            "body": [cta_text],
        },
    }
    cta_yaml_path = output_dir / "slide_cta.yaml"
    cta_yaml_path.write_text(yaml.dump(cta_config, default_flow_style=False))

    print(f"  Generating CTA slide...")
    cmd = [
        sys.executable, str(REPO_ROOT / "scripts" / "make_carousel.py"),
        "--config", str(cta_yaml_path),
        "--slide",
        "--output", str(output_dir / "slide_cta_output"),
    ]
    if ratio_arg:
        cmd.extend(["--ratio", ratio_arg])
    subprocess.run(cmd, capture_output=True, text=True)

    print(f"\n  Carousel output → {output_dir}")
    return output_dir


def produce_video(post: dict[str, Any], params: dict[str, Any]) -> Path:
    """Generate a video using make_video.py."""
    output_dir = Path(post["output_dir"])
    draft = post.get("ai_draft", {})
    media_files = [Path(f) for f in post.get("media_files", [])]

    screenshot = None
    if media_files:
        screenshot = str(media_files[0])
    elif post.get("screenshot"):
        screenshot = post["screenshot"]

    video_config = {
        "topic": post.get("title", ""),
        "text": post.get("selftext", ""),
        "screenshot": screenshot or "",
        "brand": params.get("brand_name", "evolving-ai").lower().replace(" ", "-"),
        "duration_target": params.get("duration", 35),
        "output_dir": str(output_dir / "video_output"),
    }

    config_path = output_dir / "video_config.yaml"
    config_path.write_text(yaml.dump(video_config, default_flow_style=False))

    print(f"\n  Generating video...")
    cmd = [
        sys.executable, str(REPO_ROOT / "scripts" / "make_video.py"),
        "--config", str(config_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        log.warning("Video generation issue: %s", result.stderr[-500:])
        print(f"  ⚠ Video generation had issues. Check logs.")
    else:
        print(f"  Video generated.")

    print(f"\n  Video output → {output_dir / 'video_output'}")
    return output_dir


# ---------------------------------------------------------------------------
# Summary + confirmation
# ---------------------------------------------------------------------------

def show_enrichment_summary(post: dict[str, Any], params: dict[str, Any]) -> bool:
    """Show the AI-drafted content and ask for confirmation before producing."""
    draft = post.get("ai_draft", {})

    print(f"\n{'='*70}")
    print(f"  AI DRAFT SUMMARY")
    print(f"{'='*70}")
    print(f"  Hook:       {draft.get('hook', '(none)')}")
    print(f"  Headline:   {draft.get('headline', '(none)')}")
    if draft.get("body_bullets"):
        print(f"  Bullets:")
        for b in draft["body_bullets"]:
            print(f"    • {b}")
    if draft.get("commentary"):
        print(f"  Take:       {draft['commentary']}")
    if draft.get("key_stat"):
        print(f"  Key stat:   {draft['key_stat']}")
    if draft.get("cta"):
        print(f"  CTA:        {draft['cta']}")
    print()

    if post.get("video_download_failed"):
        print(f"  ⚠ WARNING: This post has a VIDEO that could NOT be downloaded.")
        print(f"    The pipeline will use a screenshot or fallback image instead.")
        print()

    if post.get("media_files"):
        print(f"  Media: {len(post['media_files'])} file(s) downloaded")
    else:
        print(f"  Media: None (will use screenshot/placeholder)")

    print(f"  Format:     {params['format']}")
    if params["format"] == "carousel":
        print(f"  Slides:     {params.get('num_slides', 5)}")
        print(f"  Ratio:      {params.get('ratio', 'square')}")
    print(f"{'='*70}")

    confirm = input("\n  Proceed with production? [Y/n]: ").strip().lower()
    return confirm in ("", "y", "yes")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Autopilot: discover → review → enrich → produce"
    )
    parser.add_argument(
        "--subreddits", type=str, default=None,
        help="Comma-separated subreddit list (default: AI-related subs)"
    )
    parser.add_argument(
        "--limit", type=int, default=8,
        help="Max posts to fetch per subreddit (default: 8)"
    )
    parser.add_argument(
        "--skip-discover", action="store_true",
        help="Skip discovery; provide --post-url instead"
    )
    parser.add_argument(
        "--post-url", type=str, default=None,
        help="Directly use this Reddit post URL (skip discovery)"
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    print()
    print("  ┌─────────────────────────────────────┐")
    print("  │   AUTOPILOT — Content Pipeline      │")
    print("  │   discover → review → produce       │")
    print("  └─────────────────────────────────────┘")

    # Stage 1: Discover or use provided URL
    if args.skip_discover or args.post_url:
        if not args.post_url:
            args.post_url = input("\n  Enter Reddit post URL: ").strip()
        selected = {
            "url": args.post_url,
            "title": "(loading...)",
            "permalink": "",
            "subreddit": "",
            "score": 0,
            "num_comments": 0,
            "is_video": False,
            "post_type": "",
        }
    else:
        subreddits = args.subreddits.split(",") if args.subreddits else DEFAULT_SUBREDDITS
        print(f"\n  Discovering posts from: {', '.join(f'r/{s}' for s in subreddits)}")
        print(f"  (this takes ~{len(subreddits) * 5}s)\n")

        posts = discover_posts(subreddits, limit=args.limit)
        if not posts:
            print("  No posts found. Exiting.")
            return

        print(f"\n  Found {len(posts)} posts total.")
        selected = present_candidates(posts)
        if selected is None:
            print("  Cancelled.")
            return

    print(f"\n  Selected: {selected.get('title', selected['url'])}")

    # Stage 3: Decide format
    params = decide_format()

    # Stage 4: Enrich
    enriched = enrich_post(selected, params)

    # Show summary + confirm
    if not show_enrichment_summary(enriched, params):
        print("  Cancelled. Draft saved at:", enriched["output_dir"])
        return

    # Stage 5: Produce
    if params["format"] == "carousel":
        produce_carousel(enriched, params)
    else:
        produce_video(enriched, params)

    print(f"\n  Done! Output at: {enriched['output_dir']}")
    print()


if __name__ == "__main__":
    main()

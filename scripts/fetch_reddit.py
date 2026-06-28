#!/usr/bin/env python3
"""
fetch_reddit.py — Download a Reddit post's text + media for the carousel pipeline.

Uses Playwright (headless Chrome) to render the Reddit page and extract post
metadata + media URLs, since Reddit's JSON API now requires OAuth.

Output:
  <output_dir>/
    post.json          — metadata (title, selftext, author, subreddit, score, etc.)
    media/             — downloaded images, videos, gallery items
      01.png / 01.jpg  — images (zero-padded)
      01.mp4           — video (muxed via yt-dlp)
    screenshot.png     — full-page screenshot of the post (optional, --screenshot)

Usage:
    .venv/bin/python scripts/fetch_reddit.py "https://www.reddit.com/r/..."
    .venv/bin/python scripts/fetch_reddit.py "https://www.reddit.com/r/..." -o output/my-post
    .venv/bin/python scripts/fetch_reddit.py "https://www.reddit.com/r/..." --screenshot
    .venv/bin/python scripts/fetch_reddit.py "https://www.reddit.com/r/..." --json-only

Works with:
    - Image posts (i.redd.it)
    - Video posts (v.redd.it)
    - Gallery posts (multiple images)
    - Text/self posts (selftext)
    - Link posts (external URL)
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import shutil
import subprocess
import sys
import urllib.request
import urllib.error
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

log = logging.getLogger("fetch_reddit")


# ---------------------------------------------------------------------------
# Playwright-based extraction
# ---------------------------------------------------------------------------

def fetch_post_playwright(url: str) -> dict[str, Any]:
    """Render a Reddit post page and extract metadata from shreddit-post element."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(user_agent=USER_AGENT)
        page = ctx.new_page()

        log.info("Loading page: %s", url)
        page.goto(url, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(3000)

        # Reddit occasionally navigates/redirects after initial load — retry content()
        for _attempt in range(3):
            try:
                page.wait_for_load_state("load", timeout=10000)
                html = page.content()
                break
            except Exception:
                page.wait_for_timeout(2000)
        else:
            html = ""

        # Extract post body text (selftext)
        selftext = ""
        body_el = page.locator('[slot="text-body"]').first
        if body_el.count() > 0:
            try:
                selftext = body_el.inner_text(timeout=3000)
            except Exception:
                pass

        # Try to get gallery image URLs from the DOM
        gallery_urls: list[str] = []
        gallery_imgs = page.locator("gallery-carousel img, ul[role='list'] li img")
        if gallery_imgs.count() > 0:
            for i in range(gallery_imgs.count()):
                src = gallery_imgs.nth(i).get_attribute("src", timeout=2000)
                if src and "redd.it" in src:
                    gallery_urls.append(src.replace("&amp;", "&"))

        # Screenshot the post element for --screenshot mode
        screenshot_bytes: bytes | None = None
        post_el = page.locator("shreddit-post").first
        if post_el.count() > 0:
            try:
                screenshot_bytes = post_el.screenshot(timeout=5000)
            except Exception:
                pass

        browser.close()

    # Parse shreddit-post attributes from HTML
    posts = re.findall(r"<shreddit-post[^>]+>", html)
    if not posts:
        log.error("No shreddit-post element found — page may require login")
        return {}

    tag = posts[0]
    attrs = dict(re.findall(r'([\w-]+)="([^"]*?)"', tag))

    # Detect media type
    content_href = attrs.get("content-href", "")
    is_video = "is-video-post" in tag or attrs.get("post-type") == "video"
    is_gallery = attrs.get("post-type") == "gallery"

    # Extract media URL for image posts from content-href
    media_url = ""
    if not is_video and not is_gallery:
        if any(h in content_href for h in ("i.redd.it", "i.imgur.com", "preview.redd.it")):
            media_url = content_href

    # For image posts, also check for the main post image in HTML
    if not media_url and not is_video and not is_gallery:
        img_match = re.search(
            r'<img[^>]+src="(https://(?:preview|i)\.redd\.it/[^"]+)"[^>]*class="[^"]*media[^"]*"',
            html
        )
        if img_match:
            media_url = img_match.group(1).replace("&amp;", "&")

    post_data = {
        "title": attrs.get("post-title", ""),
        "selftext": selftext,
        "author": attrs.get("author", ""),
        "subreddit": attrs.get("subreddit-prefixed-name", "").lstrip("r/"),
        "score": int(attrs.get("score", "0") or "0"),
        "permalink": attrs.get("permalink", ""),
        "content_href": content_href,
        "is_video": is_video,
        "is_gallery": is_gallery,
        "num_comments": int(attrs.get("comment-count", "0") or "0"),
        "post_type": attrs.get("post-type", ""),
        "media_url": media_url,
        "gallery_urls": gallery_urls,
        "_screenshot_bytes": screenshot_bytes,
    }

    return post_data


# ---------------------------------------------------------------------------
# Media download helpers
# ---------------------------------------------------------------------------

def download_file(url: str, dest: Path) -> Path:
    """Download a URL to a local file path."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(dest, "wb") as f:
            shutil.copyfileobj(resp, f)
    return dest


def download_video_ytdlp(url: str, dest_dir: Path) -> Path | None:
    """Use yt-dlp to download+mux Reddit video (v.redd.it splits audio/video).

    Requires Reddit authentication via cookies. Falls back gracefully.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    output_template = str(dest_dir / "01.%(ext)s")

    # Try with browser cookies first. Chrome is intentionally EXCLUDED: yt-dlp
    # decrypting Chrome's cookie store triggers a macOS "Chrome Safe Storage"
    # Keychain prompt. Safari (and Firefox) carry the logged-in Reddit session
    # without that prompt, so we use them instead.
    for browser in ("safari", "firefox"):
        cmd = [
            "yt-dlp",
            "--cookies-from-browser", browser,
            "--no-playlist",
            "--format", "bestvideo+bestaudio/best",
            "--merge-output-format", "mp4",
            "--output", output_template,
            "--quiet",
            "--no-warnings",
            url,
        ]
        try:
            subprocess.run(cmd, check=True, capture_output=True, timeout=60)
            for f in sorted(dest_dir.glob("01.*")):
                if f.suffix in (".mp4", ".mkv", ".webm"):
                    return f
        except (subprocess.CalledProcessError, FileNotFoundError):
            continue

    # Try without cookies as last resort
    cmd = [
        "yt-dlp",
        "--no-playlist",
        "--format", "bestvideo+bestaudio/best",
        "--merge-output-format", "mp4",
        "--output", output_template,
        "--quiet",
        "--no-warnings",
        url,
    ]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=60)
    except (subprocess.CalledProcessError, FileNotFoundError) as e:
        log.warning("yt-dlp failed (all methods): %s", e)
        return None

    for f in sorted(dest_dir.glob("01.*")):
        if f.suffix in (".mp4", ".mkv", ".webm"):
            return f
    return None


def download_video_playwright(url: str, dest_dir: Path) -> Path | None:
    """Fallback: use Playwright to grab the video source URL, then download it."""
    from playwright.sync_api import sync_playwright

    dest_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(user_agent=USER_AGENT)
        page = ctx.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(3000)

        # Look for a <source> or <video> element with src
        video_src = ""
        for sel in ("shreddit-player video source", "shreddit-player video", "video source", "video"):
            el = page.locator(sel).first
            if el.count() > 0:
                video_src = el.get_attribute("src", timeout=3000) or ""
                if video_src:
                    break

        browser.close()

    if not video_src:
        log.warning("Could not find video source URL in page")
        return None

    # v.redd.it URLs are just the video stream (no audio)
    dest = dest_dir / "01.mp4"
    try:
        download_file(video_src, dest)
        return dest
    except Exception as e:
        log.warning("Video download failed: %s", e)
        return None


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def fetch_post(
    url: str,
    output_dir: Path,
    json_only: bool = False,
    take_screenshot: bool = False,
) -> dict[str, Any]:
    """Fetch post data + media, return summary dict."""
    log.info("Fetching: %s", url)

    post = fetch_post_playwright(url)
    if not post:
        log.error("Failed to extract post data")
        sys.exit(1)

    output_dir.mkdir(parents=True, exist_ok=True)

    # Save screenshot if requested/available
    screenshot_bytes = post.pop("_screenshot_bytes", None)
    if take_screenshot and screenshot_bytes:
        ss_path = output_dir / "screenshot.png"
        ss_path.write_bytes(screenshot_bytes)
        log.info("Saved screenshot → %s", ss_path)
        post["screenshot"] = "screenshot.png"

    # Save metadata
    meta_path = output_dir / "post.json"
    meta_path.write_text(json.dumps(post, indent=2, ensure_ascii=False))
    log.info("Saved post.json → %s", meta_path)

    if json_only:
        return post

    # Download media
    media_dir = output_dir / "media"
    media_dir.mkdir(exist_ok=True)
    downloaded: list[str] = []

    if post["is_video"]:
        permalink = post.get("permalink", "")
        full_url = f"https://www.reddit.com{permalink}" if permalink else url
        log.info("Downloading video via yt-dlp...")
        result = download_video_ytdlp(full_url, media_dir)
        if not result:
            log.info("yt-dlp failed, trying Playwright fallback...")
            result = download_video_playwright(full_url, media_dir)
        if result:
            downloaded.append(result.name)
            log.info("Downloaded video → %s", result)
        else:
            log.warning("Video download failed entirely")

    elif post["is_gallery"] and post["gallery_urls"]:
        for i, img_url in enumerate(post["gallery_urls"], 1):
            ext = Path(img_url.split("?")[0]).suffix or ".jpg"
            dest = media_dir / f"{i:02d}{ext}"
            try:
                download_file(img_url, dest)
                downloaded.append(dest.name)
                log.info("Downloaded gallery image %d → %s", i, dest)
            except urllib.error.URLError as e:
                log.warning("Failed gallery image %d: %s", i, e)

    elif post["media_url"]:
        img_url = post["media_url"]
        ext = Path(img_url.split("?")[0]).suffix or ".jpg"
        dest = media_dir / f"01{ext}"
        try:
            download_file(img_url, dest)
            downloaded.append(dest.name)
            log.info("Downloaded image → %s", dest)
        except urllib.error.URLError as e:
            log.warning("Failed to download image: %s", e)

    post["downloaded_media"] = downloaded
    meta_path.write_text(json.dumps(post, indent=2, ensure_ascii=False))

    return post


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download a Reddit post's text + media for the carousel pipeline."
    )
    parser.add_argument("url", help="Reddit post URL")
    parser.add_argument(
        "-o", "--output",
        type=Path,
        default=None,
        help="Output directory (default: output/reddit/<post_id>)",
    )
    parser.add_argument(
        "--json-only",
        action="store_true",
        help="Only fetch metadata, skip media download",
    )
    parser.add_argument(
        "--screenshot",
        action="store_true",
        help="Save a screenshot of the post element",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    # Derive output dir from post ID if not specified
    if args.output is None:
        parts = args.url.rstrip("/").split("/")
        try:
            idx = parts.index("comments")
            post_id = parts[idx + 1]
        except (ValueError, IndexError):
            post_id = "unknown"
        args.output = REPO_ROOT / "output" / "reddit" / post_id

    summary = fetch_post(
        args.url, args.output,
        json_only=args.json_only,
        take_screenshot=args.screenshot,
    )

    print(f"\n{'='*60}")
    sub = summary.get("subreddit", "?")
    author = summary.get("author", "?")
    score = summary.get("score", 0)
    print(f"  r/{sub}  •  u/{author}  •  ↑{score}")
    print(f"  {summary.get('title', '(no title)')}")
    if summary.get("selftext"):
        preview = summary["selftext"][:150].replace("\n", " ")
        print(f"  Body: {preview}...")
    if summary.get("downloaded_media"):
        print(f"  Media: {', '.join(summary['downloaded_media'])}")
    if summary.get("screenshot"):
        print(f"  Screenshot: {summary['screenshot']}")
    print(f"  Saved to: {args.output}")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()

# scripts/pipeline/engine.py
from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import threading
from pathlib import Path

import yaml

from . import Report
from . import sources as _sources
from .sources import fallback_id
from .registry import Template
from scripts.fetch_reddit import (
    fetch_post_playwright,
    download_file,
    download_video_ytdlp,
)
from scripts.auto_draft import draft_from_topic

log = logging.getLogger("pipeline.engine")

REPO_ROOT = Path(__file__).resolve().parents[2]      # .../ai-news-shorts-channel
PYTHON = str(REPO_ROOT / ".venv" / "bin" / "python")
SCRIPTS = REPO_ROOT / "scripts"
TEMPLATES_DIR = REPO_ROOT / "renderer" / "templates"
AUTOPILOT_OUT = REPO_ROOT / "output" / "autopilot"   # output/autopilot/<id>/


class CancelledError(Exception):
    """Raised by produce() when a cancel_event is set mid-render. (spec §5.4)"""


def discover(sources: dict, report: Report) -> list[dict]:
    """Thin re-export of sources.discover for a single engine entrypoint."""
    return _sources.discover(sources, report)


def _item_output_dir(candidate: dict) -> Path:
    """Resolve (and create) output/autopilot/<id>/ for this candidate.

    Uses candidate["id"] if present, else a sha1 of its url (fallback_id),
    else the literal "unknown".
    """
    ident = candidate.get("id") or (
        fallback_id(candidate["url"]) if candidate.get("url") else "unknown"
    )
    out_dir = AUTOPILOT_OUT / ident
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def enrich(candidate: dict, fmt: str, report: Report) -> dict:
    """Fetch full post -> download media -> Claude draft. Returns the candidate
    MUTATED/augmented with enrichment, ready for produce(). Added/updated keys:

        candidate["screenshot"]   : str | None   # local path to screenshot
        candidate["media_path"]   : str | None   # downloaded image/video local path
        candidate["draft"]        : dict          # auto_draft.draft_from_topic(...) output
        candidate["warnings"]     : list[str]     # appended-to (video DL failure etc.)

    Stage reporting (controlled, with pct):
        report("enrich", "fetching post…", 0.2)
        report("enrich", "downloading media…", 0.5)   # video DL failure -> WARNING, continue
        report("enrich", "drafting copy…", 0.8)
        report("enrich", "enriched", 1.0)

    Video-download failure is a WARNING not an error: append
    "video couldn't download — used screenshot" to candidate["warnings"] and
    continue with the screenshot fallback. (spec §5.4)
    """
    candidate.setdefault("warnings", [])
    out_dir = _item_output_dir(candidate)
    candidate["output_dir"] = str(out_dir)

    report("enrich", "fetching post…", 0.2)
    url = candidate.get("url", "")
    full_post = fetch_post_playwright(url) if url else {}
    full_post = full_post or {}

    screenshot_bytes = full_post.pop("_screenshot_bytes", None)
    candidate["screenshot"] = None
    if screenshot_bytes:
        ss_path = out_dir / "screenshot.png"
        ss_path.write_bytes(screenshot_bytes)
        candidate["screenshot"] = str(ss_path)
    elif url:
        # Fallback screenshot: if fetch_post_playwright didn't return one
        # (e.g. page loaded but screenshot was empty), try a dedicated capture.
        candidate["screenshot"] = _fallback_screenshot(url, out_dir)

    candidate["full_post"] = full_post
    (out_dir / "post.json").write_text(
        json.dumps(full_post, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    candidate["media_path"] = _download_media(
        full_post, out_dir, report, warnings=candidate["warnings"]
    )

    # Deep enrichment: scrape comments + read EVERY linked article (content_href
    # + links inside the selftext) for richer AI drafts. Also collects media
    # candidates (og:image / og:video / YouTube) from those linked pages.
    candidate["_deep_context"] = _deep_enrich(candidate, full_post, report)

    # Media fallback chain for posts with no native image/video:
    #   1. media from the post's outbound links (article og:image, linked video)
    #   2. only then the page screenshot placeholder.
    if not candidate["media_path"]:
        candidate["media_path"] = _download_link_media(
            candidate, out_dir, report, warnings=candidate["warnings"]
        )
    if not candidate["media_path"] and candidate["screenshot"]:
        candidate["has_screenshot"] = True
        if candidate.get("media_type") == "none":
            candidate["media_type"] = "image"

    candidate["draft"] = _draft(candidate, full_post, report)

    (out_dir / "enriched.json").write_text(
        json.dumps(
            {k: v for k, v in candidate.items() if k != "raw"},
            indent=2, ensure_ascii=False, default=str,
        ),
        encoding="utf-8",
    )
    report("enrich", "enriched", 1.0)
    return candidate


# Selectors for the primary CONTENT element of a page, tried in order. The goal
# is to screenshot just the post/tweet/article — not the surrounding page chrome
# (X's "New to X?" sidebar, sign-up banners, "Relevant people", nav rails). The
# first selector that resolves to a visible element wins; if none match we fall
# back to the full viewport.
_CONTENT_SELECTORS = (
    'article[data-testid="tweet"]',   # X / Twitter — the primary tweet card
    'article[role="article"]',        # X permalink article (older markup)
    "shreddit-post",                  # Reddit (also handled upstream)
    "article",                        # generic articles / blog posts
    "main article",
    '[role="main"] article',
)


def _fallback_screenshot(url: str, out_dir: Path) -> str | None:
    """Last-resort Playwright screenshot when fetch_post_playwright didn't
    capture one. Clips to the page's primary content element (tweet/article)
    when one is found, so X tweets don't drag in the sign-up sidebar/banners;
    otherwise captures the viewport. Returns the screenshot path or None."""
    ss_path = out_dir / "screenshot.png"
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            # Taller viewport so a full tweet card fits without the page chrome.
            ctx = browser.new_context(viewport={"width": 1080, "height": 1350})
            page = ctx.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(3000)

            shot = None
            for sel in _CONTENT_SELECTORS:
                try:
                    el = page.locator(sel).first
                    if el.count() > 0 and el.is_visible():
                        shot = el.screenshot(timeout=5000)
                        break
                except Exception:  # noqa: BLE001 — try the next selector
                    continue

            if shot is not None:
                ss_path.write_bytes(shot)
            else:
                page.screenshot(path=str(ss_path), full_page=False)
            browser.close()
            if ss_path.exists() and ss_path.stat().st_size > 0:
                return str(ss_path)
    except Exception as e:  # noqa: BLE001
        log.warning("fallback screenshot failed: %s", e)
    return None


def _download_media(full_post: dict, out_dir: Path, report: Report,
                    warnings: list[str] | None = None) -> str | None:
    """Download the post's primary media into <out_dir>/media/. Returns the
    local path of the first downloaded file, or None.

    Video-download failure is a WARNING, not an error: appends
    "video couldn't download — used screenshot" to `warnings` and returns None
    so enrich() falls back to the screenshot. (spec §5.4)
    """
    report("enrich", "downloading media…", 0.5)
    media_dir = out_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)

    if full_post.get("is_video"):
        permalink = full_post.get("permalink", "")
        vid_url = f"https://www.reddit.com{permalink}" if permalink else ""
        result = download_video_ytdlp(vid_url, media_dir) if vid_url else None
        if result is None:
            if warnings is not None:
                warnings.append("video couldn't download — used screenshot")
            log.warning("video download failed; using screenshot fallback")
            return None
        return str(result)

    if full_post.get("is_gallery") and full_post.get("gallery_urls"):
        first: str | None = None
        for i, img_url in enumerate(full_post["gallery_urls"], 1):
            ext = Path(img_url.split("?")[0]).suffix or ".jpg"
            dest = media_dir / f"{i:02d}{ext}"
            try:
                download_file(img_url, dest)
                if first is None:
                    first = str(dest)
            except Exception as e:  # noqa: BLE001 — non-fatal per-image
                log.warning("gallery image %d failed: %s", i, e)
        return first

    media_url = full_post.get("media_url")
    if media_url:
        ext = Path(media_url.split("?")[0]).suffix or ".jpg"
        dest = media_dir / f"01{ext}"
        try:
            download_file(media_url, dest)
            return str(dest)
        except Exception as e:  # noqa: BLE001 — non-fatal
            log.warning("image download failed: %s", e)
            return None

    return None


def _scrape_comments(url: str, max_comments: int = 5) -> list[str]:
    """Fetch top comments from a Reddit post page. Returns up to max_comments
    comment texts. Never raises — returns [] on failure."""
    if not url:
        return []
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                )
            )
            page = ctx.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(3000)
            # Reddit renders comments in <shreddit-comment> elements
            comments = []
            comment_els = page.locator("shreddit-comment [slot='comment'] p, "
                                       "shreddit-comment .md p")
            count = min(comment_els.count(), max_comments * 3)
            seen = set()
            for i in range(count):
                try:
                    text = comment_els.nth(i).inner_text(timeout=1000).strip()
                    if text and len(text) > 20 and text not in seen:
                        seen.add(text)
                        comments.append(text)
                        if len(comments) >= max_comments:
                            break
                except Exception:
                    continue
            browser.close()
            return comments
    except Exception as e:  # noqa: BLE001
        log.warning("comment scrape failed: %s", e)
        return []


# Links we never treat as readable articles: reddit-internal plumbing, raw
# image/video hosts (they're media, handled elsewhere), and login-walled socials.
_NON_ARTICLE_DOMAINS = ("reddit.com", "redd.it", "imgur.com", "v.redd.it",
                        "twitter.com", "x.com", "instagram.com", "tiktok.com",
                        "discord.gg", "discord.com")
_VIDEO_DOMAINS = ("youtube.com", "youtu.be")
_URL_RE = re.compile(r"https?://[^\s<>\)\]\"']+")
MAX_LINKED_ARTICLES = 3   # playwright fetches are ~2-5s each; cap the crawl


def _post_links(full_post: dict) -> list[str]:
    """Every outbound URL a post carries: the content_href (link posts) PLUS
    any links written inside the selftext (text posts routinely bury the real
    source there). Deduped, order-preserving, trailing punctuation stripped."""
    links: list[str] = []
    href = (full_post.get("content_href") or "").strip()
    if href:
        links.append(href)
    body = full_post.get("selftext") or ""
    links.extend(_URL_RE.findall(body))
    out, seen = [], set()
    for u in links:
        u = u.rstrip(".,;:!?")
        key = u.rstrip("/")
        if key and key not in seen:
            seen.add(key)
            out.append(u)
    return out


def _is_article_link(url: str) -> bool:
    return not any(d in url for d in _NON_ARTICLE_DOMAINS + _VIDEO_DOMAINS)


def _fetch_article(url: str) -> dict:
    """Fetch an external article: main text, og:image URL, and og:video URL.
    Returns {"text": str, "og_image": str|None, "og_video": str|None};
    never raises. The og:image is the same picture the operator would grab by
    hand for a slide, so it doubles as the media fallback for text-only posts."""
    empty = {"text": "", "og_image": None, "og_video": None}
    if not url or not _is_article_link(url):
        return empty
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(2000)

            def meta(prop: str) -> str | None:
                el = page.locator(f'meta[property="{prop}"], meta[name="{prop}"]').first
                try:
                    if el.count() > 0:
                        val = (el.get_attribute("content", timeout=2000) or "").strip()
                        return val or None
                except Exception:
                    pass
                return None

            og_image = meta("og:image")
            og_video = meta("og:video") or meta("og:video:url")

            text = ""
            for selector in ("article", "main", "[role='main']",
                             ".post-content", ".entry-content"):
                el = page.locator(selector).first
                if el.count() > 0:
                    try:
                        text = el.inner_text(timeout=3000)
                        break
                    except Exception:
                        continue
            if not text:
                try:
                    text = page.locator("body").inner_text(timeout=3000)
                except Exception:
                    text = ""
            browser.close()
            return {"text": text[:3000], "og_image": og_image, "og_video": og_video}
    except Exception as e:  # noqa: BLE001
        log.warning("article fetch failed for %s: %s", url, e)
        return empty


def _deep_enrich(candidate: dict, full_post: dict, report: Report) -> str:
    """Gather additional context: top comments + EVERY linked article's text
    (content_href + links inside the selftext, capped). Returns a combined
    context string for the AI draft, and stashes any media found on the linked
    pages in candidate["_link_media"] so enrich() can use it as a media
    fallback for posts with no native image/video."""
    report("enrich", "gathering context (comments + links)…", 0.6)
    extra_parts: list[str] = []

    # Top comments — social proof, counterarguments, key facts
    url = candidate.get("url", "")
    comments = _scrape_comments(url, max_comments=5)
    if comments:
        extra_parts.append("Top comments (social context):")
        for i, c in enumerate(comments, 1):
            extra_parts.append(f"  {i}. {c[:300]}")

    # Linked articles — deeper source material. Text posts often carry the real
    # story behind a link in the selftext, so read those too, not just content_href.
    links = _post_links(full_post)
    video_links = [u for u in links if any(d in u for d in _VIDEO_DOMAINS)]
    article_links = [u for u in links if _is_article_link(u)][:MAX_LINKED_ARTICLES]
    link_images: list[str] = []
    link_videos: list[str] = list(video_links)
    for href in article_links:
        art = _fetch_article(href)
        if art["text"]:
            extra_parts.append(f"\nLinked article ({href[:80]}):")
            extra_parts.append(art["text"][:2000])
        if art["og_image"]:
            link_images.append(art["og_image"])
        if art["og_video"]:
            link_videos.append(art["og_video"])
    candidate["_link_media"] = {"images": link_images, "videos": link_videos}
    if article_links or video_links:
        log.info("deep enrich: %d article link(s) read, %d image / %d video "
                 "candidates from links", len(article_links),
                 len(link_images), len(link_videos))

    return "\n".join(extra_parts)


def _download_link_media(candidate: dict, out_dir: Path, report: Report,
                         warnings: list[str] | None = None) -> str | None:
    """Media fallback for posts with no native image/video: pull media from the
    post's OUTBOUND links instead of settling for a page screenshot.
    Priority: a linked video (YouTube / og:video via yt-dlp) beats a linked
    article's og:image. Returns the local path or None; sets media_type."""
    lm = candidate.get("_link_media") or {}
    videos = lm.get("videos") or []
    images = lm.get("images") or []
    if not videos and not images:
        return None
    report("enrich", "fetching media from linked pages…", 0.7)
    media_dir = out_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)

    for vurl in videos[:2]:
        result = download_video_ytdlp(vurl, media_dir)
        if result is not None:
            candidate["media_type"] = "video"
            log.info("link media: downloaded video from %s", vurl[:80])
            return str(result)
        log.warning("link video download failed: %s", vurl[:80])

    for iurl in images[:3]:
        ext = Path(iurl.split("?")[0]).suffix.lower()
        if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
            ext = ".jpg"
        dest = media_dir / f"01{ext}"
        try:
            download_file(iurl, dest)
            if dest.exists() and dest.stat().st_size > 1024:   # not an error stub
                candidate["media_type"] = "image"
                log.info("link media: downloaded og:image from %s", iurl[:80])
                return str(dest)
        except Exception as e:  # noqa: BLE001 — try the next candidate
            log.warning("link image download failed: %s", e)

    if warnings is not None:
        warnings.append("no native media; linked-page media also failed — used screenshot")
    return None


def _draft(candidate: dict, full_post: dict, report: Report) -> dict:
    """Call auto_draft.draft_from_topic with enriched context: title + body +
    top comments + linked article. Never raises — on failure returns a minimal
    fallback dict.
    """
    report("enrich", "drafting copy…", 0.8)
    title = candidate.get("title") or full_post.get("title", "")
    sub = full_post.get("subreddit") or candidate.get("source_handle", "")
    text = full_post.get("selftext") or candidate.get("body", "") or None

    topic = title
    if sub:
        topic += f"\n\nContext: post from r/{sub}"
    if text:
        topic += f"\n\nPost body:\n{text[:2000]}"

    # Deep enrichment: comments + linked article for more viral content
    deep_context = candidate.get("_deep_context", "")
    if deep_context:
        topic += f"\n\n--- Additional context (use for richer, more engaging content) ---\n{deep_context}"

    try:
        return draft_from_topic(topic, text)
    except Exception as e:  # noqa: BLE001 — degrade, never kill enrich
        log.warning("AI draft failed: %s", e)
        return {"error": str(e), "hook": title[:60], "headline": title[:30]}


# Known brand registry keys (assets/brands/_registry.json). Matched against
# candidate text on WORD boundaries (see _brand_key) so a key never matches
# inside an unrelated word; default is "_default".
_BRAND_KEYS = ("anthropic", "google", "openai", "meta", "mistral", "xai")


def _brand_key(text: str) -> str:
    """Map free text (title/subreddit) to a brand key in
    assets/brands/_registry.json. Returns "_default" when nothing matches.

    Matches on whole words, not substrings: tokenize on non-alphanumerics so
    "meta" does NOT match inside "metaphor" and "xai" does NOT match inside an
    unrelated word. (Substring matching mislabels the brand -> wrong accent/logo.)
    """
    words = set(re.split(r"[^a-z0-9]+", (text or "").lower()))
    for key in _BRAND_KEYS:
        if key in words:
            return key
    return "_default"


def _build_command(template: Template, config_path: Path, out_dir: Path,
                   ratio: str | None, has_music: bool = False) -> list[str]:
    base = [PYTHON, str(SCRIPTS / template.orchestrator),
            "--config", str(config_path)]
    if template.orchestrator == "make_carousel.py":
        base += ["--output", str(out_dir)]
        if template.carousel_kind == "slide":
            base += ["--slide"]
        elif template.carousel_kind == "screenshot":
            base += ["--screenshot"]
        elif template.carousel_kind == "static":
            base += ["--static"]
        elif template.carousel_kind == "cover" and not has_music:
            # Auto-downgrade to static when no music is available
            base += ["--static"]
            log.info("carousel-cover downgraded to static (no music)")
        # carousel_kind == "cover" with music -> no flag (animated default)
        if ratio:
            base += ["--ratio", ratio]
    elif template.orchestrator == "make_video.py":
        # --output-dir is the item dir itself (one output dir per item — D7).
        base += ["--template", template.name, "--output-dir", str(out_dir)]
        # diy-style / news-reel auto-draft by default
    elif template.orchestrator == "make_simple_video.py":
        # VERIFIED CLI (D6): --output (NOT --output-dir), DOES accept --template.
        base += ["--output", str(out_dir), "--template", template.name]
    return base


def _cover_media(candidate: dict) -> str | None:
    """Pick the cover media: downloaded media first, else the screenshot."""
    return candidate.get("media_path") or candidate.get("screenshot")


def _media_is_dark(media_path: str | None) -> bool:
    """Check if the top-right quadrant of an image is predominantly dark.
    Used to decide whether a dark-mode or light-mode logo overlay works better.
    Returns True if the area where the badge sits is dark (mean brightness < 128)."""
    if not media_path or not Path(media_path).exists():
        return True
    try:
        from PIL import Image
        img = Image.open(media_path).convert("L")  # grayscale
        w, h = img.size
        # Sample the top-right quadrant (where badge sits)
        box = (w // 2, 0, w, h // 2)
        region = img.crop(box)
        pixels = list(region.getdata())
        mean_brightness = sum(pixels) / len(pixels) if pixels else 128
        return mean_brightness < 128
    except Exception:  # noqa: BLE001
        return True


def _resolve_logo(media_path: str | None) -> tuple[str, str]:
    """Decide logo visibility and mode based on media brightness.
    Returns (logo_path, logo_mode) where logo_mode is 'dark'|'light'|'hidden'.
    - Dark media → dark logo (transparent badge, logo blends into dark bg)
    - Light media → light logo (white badge circle for contrast)
    - If no logo files exist → hidden
    """
    logo_dir = REPO_ROOT / "assets" / "brands" / "binaryfeed"
    logo_dark = logo_dir / "logo-dark.png"
    logo_light = logo_dir / "logo-light.png"
    logo_default = logo_dir / "logo.png"

    has_dark = logo_dark.exists()
    has_light = logo_light.exists()
    if not has_dark and not has_light and not logo_default.exists():
        return ("", "hidden")

    if _media_is_dark(media_path):
        logo_file = str(logo_dark) if has_dark else str(logo_default)
        return (logo_file, "dark")
    else:
        logo_file = str(logo_light) if has_light else str(logo_default)
        return (logo_file, "light")


def _write_config(candidate: dict, template: Template, fmt: str,
                  out_dir: Path, ratio: str | None) -> Path:
    """Write the orchestrator config YAML into out_dir and return its path.
    Also stages cover media into a slides_dir for carousel templates."""
    draft = candidate.get("draft") or {}
    title = candidate.get("title", "")

    if template.orchestrator == "make_carousel.py":
        slides_dir = out_dir / "slides"
        slides_dir.mkdir(parents=True, exist_ok=True)
        cover = _cover_media(candidate)
        if cover and Path(cover).exists():
            ext = Path(cover).suffix or ".jpg"
            shutil.copyfile(cover, slides_dir / f"01{ext}")
        else:
            raise RuntimeError(
                f"no media available for carousel — media_path={candidate.get('media_path')}, "
                f"screenshot={candidate.get('screenshot')}"
            )
        cover = _cover_media(candidate)
        logo_path, logo_mode = _resolve_logo(cover)
        config: dict = {
            "slides_dir": str(slides_dir),
            "music": candidate.get("music", ""),
            "duration": int(candidate.get("duration", 5)),
            "ratio": ratio or "square",
            "brand": {
                "name": candidate.get("brand_name", "BinaryFeed"),
                "accent_color": candidate.get("accent_color", "#E91E63"),
                "logo": logo_path,
                "logo_mode": logo_mode,
                "handle": candidate.get("handle", "@binaryfeed"),
                "verified": bool(candidate.get("verified", True)),
            },
        }
        # Slide count: one-slide-per-news model. A solo post is ONE cover slide.
        # Only an explicit Setup-screen choice (_total_slides) raises the count;
        # the AI draft's recommended_slides no longer inflates it. Roundups of
        # multiple posts are built separately via engine.produce_group().
        explicit = candidate.get("_total_slides")
        total_slides = int(explicit) if explicit is not None else 1
        candidate["_total_slides"] = total_slides
        config["total_slides"] = total_slides
        if template.carousel_kind in ("cover", "static"):
            # _group_title is a vestigial solo-cover override hook — nothing sets it
            # today (roundup titles flow through produce_group's `title` arg), but a
            # caller may still set it to override the draft headline on a solo cover.
            group_title = candidate.get("_group_title")
            headline = (group_title or draft.get("headline") or draft.get("hook") or title)[:80]
            config["cover"] = {
                "headline": headline.upper(),
                "hook": draft.get("cta", "SWIPE FOR MORE →"),
            }
        elif template.carousel_kind == "slide":
            heading = (draft.get("headline") or title or "").strip()
            body = [str(b).strip() for b in (draft.get("body_bullets") or [])[:3] if str(b).strip()]
            config["slide"] = {"heading": heading, "body": body}
        # screenshot kind -> no content block
        config_path = out_dir / "carousel_config.yaml"

    elif template.orchestrator == "make_video.py":
        screenshot = candidate.get("media_path") or candidate.get("screenshot") or ""
        if not screenshot:
            raise RuntimeError(
                "no media/screenshot available for video template — "
                "post may be text-only or screenshot capture failed"
            )
        config = {
            "topic": title,
            "screenshot": screenshot,
            "brand": _brand_key(f"{title} {candidate.get('source_handle', '')}"),
            "text": candidate.get("body", ""),
            "voice": candidate.get("voice", "af_alloy"),
            "music_mood": candidate.get("music_mood", "neutral"),
            "duration_target": int(candidate.get("duration_target", 35)),
            "template": template.name,
            # One output dir per item (D7): matches --output-dir <out_dir>.
            "output_dir": str(out_dir),
        }
        config_path = out_dir / "video_config.yaml"

    else:  # make_simple_video.py
        screenshot = candidate.get("media_path") or candidate.get("screenshot") or ""
        # make_simple_video.py REQUIRES `music` (exit 2 otherwise); always write it.
        config = {
            "screenshot": screenshot,
            "music": candidate.get("music", ""),
            "duration": int(candidate.get("duration", 20)),
            "template": template.name,
        }
        config_path = out_dir / "simple_config.yaml"

    config_path.write_text(yaml.dump(config, default_flow_style=False),
                           encoding="utf-8")
    return config_path


def _member_media(candidate: dict) -> str | None:
    """A roundup slide's media: the downloaded media, else the screenshot."""
    return candidate.get("media_path") or candidate.get("screenshot")


def _member_slide_title(candidate: dict) -> str:
    """Short bold heading for a roundup slide: draft headline, else post title."""
    draft = candidate.get("draft") or {}
    return (draft.get("headline") or candidate.get("title") or "").strip()


def _member_slide_category(candidate: dict) -> str:
    """Gradient kicker label for a roundup slide: the AI-drafted category, else
    a sensible default. Empty string if undrafted (template falls back)."""
    draft = candidate.get("draft") or {}
    return (draft.get("category") or "").strip()


def _member_slide_body(candidate: dict) -> str:
    """A single flowing paragraph for the slide body (rendered as one <p>).

    Joins the draft's body_bullets into one string so the carousel template
    renders them as a connected narrative, not visually separate points."""
    draft = candidate.get("draft") or {}
    bullets = draft.get("body_bullets") or []
    sentences = [str(b).strip() for b in bullets[:3] if str(b).strip()]
    return " ".join(sentences)


def _write_group_config(*, title: str, members: list[dict], out_dir: Path,
                        ratio: str | None, music: str = "",
                        category: str | None = None, hook: str = "") -> Path:
    """Write a make_grouped_carousel.py manifest for a themed roundup: a cover
    plus one slide per member. Members with neither downloaded media nor a
    screenshot are dropped. Returns the manifest path.

    `category` (cover kicker) and `hook` (cover subheading) round out the manifest
    so it is schema-identical to run_batch's — the dashboard Produce tab reads
    both. When `category` is None it is derived from the most common slide
    category; `hook` defaults to the standing BinaryFeed cover line."""
    slides: list[dict] = []
    for m in members:
        media = _member_media(m)
        if not media or not Path(media).exists():
            log.warning("group member %s has no usable media; dropping from roundup",
                        m.get("id") or m.get("title"))
            continue
        slides.append({
            "media": str(media),
            "title": _member_slide_title(m),
            "body": _member_slide_body(m),
            "category": _member_slide_category(m),
            "fit": "auto",
        })

    # Cover kicker: the most common non-empty slide category (a research-heavy
    # roundup reads "RESEARCH"; mixed → "AI NEWS"), unless one was passed in.
    cats = [s["category"] for s in slides if s.get("category")]
    cover_category = category or (max(set(cats), key=cats.count) if cats else "AI NEWS")

    config: dict = {
        "title": title,
        "category": cover_category,
        "ratio": ratio or "square",
        "output": str(out_dir),
        "music": music or "",
        "brand": {
            "name": "BinaryFeed",
            "handle": "@binaryfeed",
            "accent_color": "#E91E63",
        },
        "slides": slides,
        # cover subheading — the dashboard's grouped editor reads this.
        "hook": hook or "The stories everyone in AI is talking about.",
    }
    config_path = out_dir / "group_config.yaml"
    config_path.write_text(yaml.dump(config, default_flow_style=False),
                           encoding="utf-8")
    return config_path


def _generate_inner_slides(candidate: dict, template: Template, out_dir: Path,
                           ratio: str | None, report: Report,
                           cancel_event: threading.Event | None,
                           has_music: bool) -> None:
    """After rendering the cover, generate inner carousel slides from body_bullets.
    Each bullet becomes a separate slide image rendered via make_carousel.py --slide."""
    draft = candidate.get("draft") or {}
    bullets = draft.get("body_bullets") or []
    total = int(candidate.get("_total_slides") or 1)
    # Generate slides 2..N (slide 1 is the cover)
    slides_to_make = bullets[:total - 1] if bullets else []
    if not slides_to_make:
        return

    slides_dir = out_dir / "slides"
    cover_media = _cover_media(candidate)

    for i, bullet_text in enumerate(slides_to_make, start=2):
        report("produce", f"rendering slide {i}/{total}…", None)
        if cancel_event and cancel_event.is_set():
            raise CancelledError("cancelled during slide generation")

        # Write a per-slide config (absolute path for slides_dir)
        slide_config: dict = {
            "slides_dir": str(slides_dir.resolve()),
            "music": "",
            "duration": 5,
            "ratio": ratio or "square",
            "brand": {
                "name": candidate.get("brand_name", "BinaryFeed"),
                "accent_color": candidate.get("accent_color", "#E91E63"),
                "logo": "",
                "logo_mode": "hidden",
                "handle": candidate.get("handle", "@binaryfeed"),
                "verified": bool(candidate.get("verified", True)),
            },
            "total_slides": total,
            "slide": {"body": [bullet_text] if isinstance(bullet_text, str) else bullet_text},
        }
        slide_cfg_path = out_dir / f"slide_{i}_config.yaml"
        slide_cfg_path.write_text(yaml.dump(slide_config, default_flow_style=False),
                                  encoding="utf-8")

        slide_out = out_dir / f"slide_{i}"
        slide_out.mkdir(parents=True, exist_ok=True)

        cmd = [PYTHON, str(SCRIPTS / "make_carousel.py"),
               "--config", str(slide_cfg_path),
               "--output", str(slide_out),
               "--slide"]
        if ratio:
            cmd += ["--ratio", ratio]

        result = subprocess.run(cmd, capture_output=True, text=True,
                                cwd=str(REPO_ROOT), timeout=60)
        if result.returncode != 0:
            log.warning("slide %d failed: %s", i, result.stdout[-200:] if result.stdout else "")
            continue
        # Find the generated cover.png in the slide output and rename to slide_N.png
        slide_png = slide_out / "cover.png"
        if slide_png.exists():
            dest = out_dir / f"slide_{i}.png"
            shutil.move(str(slide_png), str(dest))
            log.info("generated %s", dest.name)


def produce(item_or_candidate, template: Template, fmt: str,
            report: Report, cancel_event: threading.Event | None = None) -> Path:
    """Render. Accepts either an ItemState (reads .candidate) or a candidate
    dict. Writes a generated config YAML into output/autopilot/<id>/, builds the
    orchestrator command from `template`, runs it as a subprocess, forwards each
    stdout line via report("produce", line, None), and returns the output Path.

    cancel_event (DECISIONS D8 / spec §5.4): an optional threading.Event. On each
    stdout-loop iteration, if it is set, terminate the orchestrator child,
    wait up to 5s, and raise CancelledError — so the render subprocess does not
    keep running after a cancel.

    Non-zero exit -> RuntimeError(f"{orchestrator} exited {code}") so the batch
    worker flips the item to error. (spec §5.4)
    """
    candidate = getattr(item_or_candidate, "candidate", item_or_candidate)
    ratio = candidate.get("ratio") or (template.ratios[0] if template.ratios else None)
    out_dir = _item_output_dir(candidate)

    config_path = _write_config(candidate, template, fmt, out_dir, ratio)
    has_music = bool(candidate.get("music"))
    cmd = _build_command(template, config_path, out_dir, ratio, has_music=has_music)

    report("produce", f"running {template.orchestrator}…", None)
    tail_lines: list[str] = []
    with subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1, cwd=str(REPO_ROOT),
    ) as proc:
        for line in proc.stdout:
            if cancel_event is not None and cancel_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    log.warning("orchestrator ignored SIGTERM; killing")
                    proc.kill()
                    proc.wait()
                raise CancelledError(f"{template.orchestrator} cancelled")
            stripped = line.rstrip("\n")
            report("produce", stripped, None)
            tail_lines.append(stripped)
            if len(tail_lines) > 10:
                tail_lines.pop(0)
    if proc.returncode != 0:
        detail = " | ".join(ln for ln in tail_lines if ln.strip()) or "no output"
        raise RuntimeError(
            f"{template.orchestrator} exited {proc.returncode}: {detail}"
        )

    # Generate inner slides if this is a carousel cover with total_slides > 1
    if (template.orchestrator == "make_carousel.py"
            and template.carousel_kind in ("cover", "static")
            and int(candidate.get("_total_slides") or 1) > 1):
        _generate_inner_slides(candidate, template, out_dir, ratio, report,
                               cancel_event, has_music)

    candidate["output_dir"] = str(out_dir)
    report("done", "produced", 1.0)
    return out_dir


def produce_group(*, title: str, members: list[dict], out_dir: Path,
                  ratio: str | None, report: Report,
                  cancel_event: threading.Event | None = None,
                  music: str = "", category: str | None = None,
                  hook: str = "") -> Path:
    """Render a themed roundup carousel (cover + one slide per member) by writing
    a make_grouped_carousel.py manifest and running it. Mirrors produce()'s
    subprocess/stdout/cancel/error contract. Returns the output dir.

    `category`/`hook` are forwarded to the manifest so it is UI-editable (the
    dashboard Produce tab reads the cover kicker + subheading)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    config_path = _write_group_config(
        title=title, members=members, out_dir=out_dir, ratio=ratio, music=music,
        category=category, hook=hook,
    )
    cmd = [PYTHON, str(SCRIPTS / "make_grouped_carousel.py"),
           "--config", str(config_path), "--output", str(out_dir)]

    report("produce", "running make_grouped_carousel.py…", None)
    tail_lines: list[str] = []
    with subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, bufsize=1, cwd=str(REPO_ROOT),
    ) as proc:
        for line in proc.stdout:
            if cancel_event is not None and cancel_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    log.warning("orchestrator ignored SIGTERM; killing")
                    proc.kill()
                    proc.wait()
                raise CancelledError("make_grouped_carousel.py cancelled")
            stripped = line.rstrip("\n")
            report("produce", stripped, None)
            tail_lines.append(stripped)
            if len(tail_lines) > 10:
                tail_lines.pop(0)
    if proc.returncode != 0:
        detail = " | ".join(ln for ln in tail_lines if ln.strip()) or "no output"
        raise RuntimeError(
            f"make_grouped_carousel.py exited {proc.returncode}: {detail}"
        )
    report("done", "produced", 1.0)
    return out_dir

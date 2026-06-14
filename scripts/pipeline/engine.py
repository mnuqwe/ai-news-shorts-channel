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

    # Fallback: if media download failed but we have a screenshot, ensure
    # has_screenshot is set so templates that need media can still use this post.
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


def _fallback_screenshot(url: str, out_dir: Path) -> str | None:
    """Last-resort Playwright screenshot when fetch_post_playwright didn't
    capture one. Returns the screenshot path or None on failure."""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context(viewport={"width": 1280, "height": 900})
            page = ctx.new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(3000)
            ss_path = out_dir / "screenshot.png"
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


def _draft(candidate: dict, full_post: dict, report: Report) -> dict:
    """Call auto_draft.draft_from_topic with a topic built from the candidate
    + fetched post. Never raises — on failure returns a minimal fallback dict.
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
        config: dict = {
            "slides_dir": str(slides_dir),
            "music": candidate.get("music", ""),
            "duration": int(candidate.get("duration", 5)),
            "ratio": ratio or "square",
            "brand": {
                "name": candidate.get("brand_name", "BinaryFeed"),
                "accent_color": candidate.get("accent_color", "#E91E63"),
                "logo": candidate.get("logo", ""),
                "handle": candidate.get("handle", "@binaryfeed"),
                "verified": bool(candidate.get("verified", True)),
            },
        }
        # Slide count chosen on Screen 3 (stored as candidate["_total_slides"] by
        # AutopilotApp.setup_confirmed). make_carousel.py reads `total_slides` to
        # draw the right number of carousel dots; only write it when present so the
        # orchestrator's own default (count of slide files) still applies otherwise.
        total_slides = candidate.get("_total_slides")
        if total_slides is not None:
            config["total_slides"] = int(total_slides)
        if template.carousel_kind in ("cover", "static"):
            # D9: prefer the draft's headline field; fall back to hook, then title.
            headline = (draft.get("headline") or draft.get("hook") or title)[:80]
            config["cover"] = {
                "headline": headline.upper(),  # carousel-cover expects condensed caps
                "hook": draft.get("cta", "SWIPE FOR MORE →"),
            }
        elif template.carousel_kind == "slide":
            body = draft.get("body_bullets") or [draft.get("headline") or title]
            config["slide"] = {"body": body}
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

    candidate["output_dir"] = str(out_dir)
    report("done", "produced", 1.0)
    return out_dir

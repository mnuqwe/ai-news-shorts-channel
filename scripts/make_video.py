#!/usr/bin/env python3
"""
make_video.py — Standalone CLI to create a video from a topic + screenshot.

Bypasses the full Layer 1-3 pipeline. Provide a simple YAML config with a
topic, screenshot, and brand name; the tool auto-drafts a script via Claude,
generates TTS + captions, picks music, and renders a final MP4.

Usage:
    python scripts/make_video.py --config topic.yaml
    python scripts/make_video.py --config topic.yaml --template news-reel
    python scripts/make_video.py --config topic.yaml --dry-run
    python scripts/make_video.py --config topic.yaml --skip-render --verbose

Config YAML (minimum 3 fields):
    topic: "Google released Gemma Skills"
    screenshot: "./gemma-tweet.png"   # local path OR URL
    brand: "google"                   # key into assets/brands/

External dependencies:
    - ffmpeg, ffprobe (brew install ffmpeg)
    - npx + Node 22+ (brew install node)
    - hyperframes (npm install in renderer/)
    - Python: kokoro, soundfile, faster-whisper, playwright, anthropic, pyyaml
    - playwright install chromium (once after pip install)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import yaml  # type: ignore

# ============================================================================
# Paths
# ============================================================================

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from render_helpers import (
    RENDERER_DIR,
    VIDEO_WIDTH,
    VIDEO_HEIGHT,
    VIDEO_FPS,
    utcnow_iso,
    media_duration_sec,
    capture_screenshot,
    generate_voiceover,
    transcribe_captions,
    write_srt,
    mix_audio,
    render_video,
    mux_final,
    extract_thumbnail,
    stage_background,
)
from post_helpers import make_slug
from auto_draft import draft_from_topic

TEMPLATES_DIR = RENDERER_DIR / "templates"
BRANDS_DIR = REPO_ROOT / "assets" / "brands"
BRANDS_REGISTRY = BRANDS_DIR / "_registry.json"
MUSIC_LIBRARY_DIR = REPO_ROOT / "assets" / "music"
MUSIC_LICENSE_JSON = MUSIC_LIBRARY_DIR / "license.json"
BRANDING_JSON = RENDERER_DIR / "branding.json"
RECENT_MUSIC_CACHE = REPO_ROOT / ".cache" / "recent_music.json"

LEGAL_MOODS = ("chill", "hype", "serious", "neutral")
RECENT_MUSIC_BLOCKLIST_LEN = 7

# ============================================================================
# Logging
# ============================================================================

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger("make_video")


# ============================================================================
# Config loading
# ============================================================================

def load_config(config_path: Path) -> dict[str, Any]:
    """Parse and validate the YAML config."""
    if not config_path.exists():
        raise RuntimeError(f"Config file not found: {config_path}")

    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise RuntimeError(f"Config must be a YAML mapping, got {type(raw).__name__}")

    # Required fields
    for field in ("topic", "screenshot", "brand"):
        if field not in raw or not raw[field]:
            raise RuntimeError(f"Config missing required field: {field}")

    # Defaults
    raw.setdefault("text", None)
    raw.setdefault("voice", os.environ.get("KOKORO_VOICE", "af_alloy"))
    raw.setdefault("music_mood", "neutral")
    raw.setdefault("template", "diy-style")
    raw.setdefault("output_dir", None)
    raw.setdefault("duration_target", 35)
    raw.setdefault("platform", "both")

    # Validate mood
    if raw["music_mood"] not in LEGAL_MOODS:
        raise RuntimeError(f"music_mood must be one of {LEGAL_MOODS}, got {raw['music_mood']!r}")

    # Validate template exists
    template_dir = TEMPLATES_DIR / raw["template"]
    if not (template_dir / "index.html").exists():
        available = [d.name for d in TEMPLATES_DIR.iterdir() if d.is_dir()]
        raise RuntimeError(
            f"Template {raw['template']!r} not found. Available: {available}"
        )

    return raw


# ============================================================================
# Brand resolution
# ============================================================================

def resolve_brand(brand_key: str) -> dict[str, Any]:
    """Look up brand in the registry, return metadata + logo path."""
    if not BRANDS_REGISTRY.exists():
        log.warning("brands registry not found at %s; using defaults", BRANDS_REGISTRY)
        return {
            "display_name": brand_key.title(),
            "primary_color": "#22D3EE",
            "glow_color": "#22D3EE",
            "logo_path": None,
        }

    registry = json.loads(BRANDS_REGISTRY.read_text(encoding="utf-8"))
    entry = registry.get(brand_key.lower(), registry.get("_default", {}))

    logo_file = entry.get("logo_file", "logo.svg")
    brand_dir = BRANDS_DIR / brand_key.lower()
    if not brand_dir.exists():
        brand_dir = BRANDS_DIR / "_default"
    logo_path = brand_dir / logo_file if brand_dir.exists() else None

    return {
        "display_name": entry.get("display_name", brand_key.title()),
        "primary_color": entry.get("primary_color", "#22D3EE"),
        "glow_color": entry.get("glow_color", "#22D3EE"),
        "logo_path": str(logo_path) if logo_path and logo_path.exists() else None,
    }


# ============================================================================
# Screenshot resolution
# ============================================================================

def resolve_screenshot(screenshot_ref: str, output_dir: Path) -> Path:
    """Copy local file or capture URL via Playwright."""
    out_path = output_dir / "source_screenshot.png"

    # Check if it's a local file
    local = Path(screenshot_ref)
    if local.exists() and local.is_file():
        log.info("[screenshot] copying local file %s", local)
        shutil.copyfile(local, out_path)
        return out_path

    # macOS screenshot filenames use   (narrow no-break space) before AM/PM.
    # YAML strips it to a regular space. Try fuzzy match in the same directory.
    if not local.exists() and local.parent.is_dir():
        import unicodedata
        target_norm = unicodedata.normalize("NFC", local.name).replace(" ", " ")
        for candidate in local.parent.iterdir():
            candidate_norm = unicodedata.normalize("NFC", candidate.name).replace(" ", " ")
            if candidate_norm == target_norm and candidate.is_file():
                log.info("[screenshot] matched (unicode-normalized) %s", candidate.name)
                shutil.copyfile(candidate, out_path)
                return out_path

    # Treat as URL
    if screenshot_ref.startswith(("http://", "https://")):
        return capture_screenshot(screenshot_ref, out_path)

    raise RuntimeError(
        f"screenshot must be a local file path or URL, got: {screenshot_ref!r}"
    )


# ============================================================================
# Music selection (simplified from render_post.py)
# ============================================================================

def pick_music(mood: str) -> dict[str, Any] | None:
    """Pick a track from assets/music/<mood>/ with recent-use blocklist."""
    import random

    def _candidates(m: str) -> list[Path]:
        d = MUSIC_LIBRARY_DIR / m
        if not d.is_dir():
            return []
        return sorted(p for p in d.iterdir() if p.suffix.lower() in (".mp3", ".wav", ".m4a"))

    pool = _candidates(mood)
    if not pool and mood != "neutral":
        pool = _candidates("neutral")
    if not pool:
        log.warning("[music] no tracks available for mood=%s; proceeding without music", mood)
        return None

    # Recent-use blocklist
    recent: list[str] = []
    if RECENT_MUSIC_CACHE.exists():
        try:
            recent = json.loads(RECENT_MUSIC_CACHE.read_text(encoding="utf-8"))
        except Exception:
            recent = []

    relpaths = [str(p.relative_to(MUSIC_LIBRARY_DIR)) for p in pool]
    fresh = [p for p, rel in zip(pool, relpaths) if rel not in recent]
    if not fresh:
        fresh = pool

    track = random.choice(fresh)
    relpath = str(track.relative_to(MUSIC_LIBRARY_DIR))

    # Update recent cache
    recent.append(relpath)
    RECENT_MUSIC_CACHE.parent.mkdir(parents=True, exist_ok=True)
    RECENT_MUSIC_CACHE.write_text(
        json.dumps(recent[-RECENT_MUSIC_BLOCKLIST_LEN:], indent=2),
        encoding="utf-8",
    )

    # License lookup
    license_entry: dict[str, Any] = {}
    if MUSIC_LICENSE_JSON.exists():
        try:
            lic_data = json.loads(MUSIC_LICENSE_JSON.read_text(encoding="utf-8"))
            for entry in lic_data.get("tracks", []):
                if entry.get("file") == relpath:
                    license_entry = entry
                    break
        except Exception:
            pass

    log.info("[music] picked %s (mood=%s)", relpath, mood)
    return {
        "path": track,
        "relpath": relpath,
        "title": license_entry.get("title"),
        "artist": license_entry.get("artist"),
        "license": license_entry.get("license"),
        "license_url": license_entry.get("license_url"),
        "mood": mood,
    }


# ============================================================================
# Stage HyperFrames composition
# ============================================================================

def stage_composition(
    *,
    template_name: str,
    work_dir: Path,
    draft: dict[str, Any],
    brand: dict[str, Any],
    words: list[dict[str, Any]],
    screenshot_path: Path,
    audio_path: Path,
    duration_sec: int,
) -> Path:
    """Copy template + assets into work_dir and inject post-data JSON."""
    template_html = TEMPLATES_DIR / template_name / "index.html"
    if not template_html.exists():
        raise RuntimeError(f"Template not found: {template_html}")

    work_dir.mkdir(parents=True, exist_ok=True)
    target_index = work_dir / "index.html"
    target_index.write_text(template_html.read_text(encoding="utf-8"), encoding="utf-8")

    # shared dark texture behind the page (templates fall back to flat colour if absent)
    stage_background(work_dir)

    # Copy assets
    target_screenshot = work_dir / "source_screenshot.png"
    target_audio = work_dir / "audio.mp3"
    shutil.copyfile(screenshot_path, target_screenshot)
    shutil.copyfile(audio_path, target_audio)

    # Copy brand logo if available
    logo_filename = "logo.svg"
    if brand.get("logo_path") and Path(brand["logo_path"]).exists():
        shutil.copyfile(brand["logo_path"], work_dir / logo_filename)

    # Load channel branding
    branding = {}
    if BRANDING_JSON.exists():
        branding = json.loads(BRANDING_JSON.read_text(encoding="utf-8"))

    # Build payload based on template type
    if template_name == "diy-style":
        payload = {
            "draft": draft,
            "brand": {
                "display_name": brand["display_name"],
                "primary_color": brand["primary_color"],
                "glow_color": brand["glow_color"],
                "logo_path": logo_filename,
            },
            "branding": branding,
            "words": words,
            "assets": {
                "screenshot": "source_screenshot.png",
                "audio": "audio.mp3",
                "logo": logo_filename,
            },
            "render": {
                "width": VIDEO_WIDTH,
                "height": VIDEO_HEIGHT,
                "fps": VIDEO_FPS,
                "duration_sec": duration_sec,
            },
        }
    else:
        # news-reel format (backward compatible)
        payload = {
            "script": {
                "headline": draft.get("headline", ""),
                "hook": draft.get("hook", ""),
                "commentary_line": draft.get("commentary", ""),
                "cta": draft.get("cta", ""),
                "source_handle": f"@{brand['display_name']}",
                "source_url": "",
                "voiceover_duration_sec": duration_sec,
                "drafted_at": utcnow_iso(),
            },
            "words": words,
            "branding": branding,
            "assets": {
                "screenshot": "source_screenshot.png",
                "audio": "audio.mp3",
            },
            "render": {
                "width": VIDEO_WIDTH,
                "height": VIDEO_HEIGHT,
                "fps": VIDEO_FPS,
                "duration_sec": duration_sec,
            },
        }

    # Inject into HTML — replace the existing post-data block (not append a second one)
    payload_json = json.dumps(payload, ensure_ascii=False)
    html = target_index.read_text(encoding="utf-8")

    marker_start = '<script id="post-data" type="application/json">'
    marker_start_alt = '<script type="application/json" id="post-data">'
    marker_end = "</script>"

    start_idx = html.find(marker_start)
    if start_idx == -1:
        start_idx = html.find(marker_start_alt)
    if start_idx == -1:
        raise RuntimeError("Template lacks a <script id=\"post-data\"> block to replace")

    # Find the closing </script> after the opening tag
    tag_end = html.find(">", start_idx) + 1
    close_idx = html.find(marker_end, tag_end)
    if close_idx == -1:
        raise RuntimeError("Template post-data block has no closing </script>")

    replacement = (
        '<script id="post-data" type="application/json">'
        f"{payload_json}"
        "</script>"
    )
    html = html[:start_idx] + replacement + html[close_idx + len(marker_end):]
    target_index.write_text(html, encoding="utf-8")

    log.info("[stage] OK work_dir=%s payload=%d bytes", work_dir, len(payload_json))
    return target_index


# ============================================================================
# Main pipeline
# ============================================================================

def make_video(
    *,
    config: dict[str, Any],
    output_dir: Path,
    skip_render: bool = False,
    keep_intermediates: bool = False,
    no_draft: bool = False,
) -> dict[str, Any]:
    """Run the full make-video pipeline."""
    started = time.time()
    output_dir.mkdir(parents=True, exist_ok=True)

    # 1. Auto-draft (or use provided fields)
    if no_draft:
        draft = {
            "hook": config.get("hook", config["topic"][:80]),
            "headline": config.get("headline", config["topic"][:40]),
            "body_bullets": config.get("body_bullets", [config["topic"]]),
            "commentary": config.get("commentary", ""),
            "voiceover_script": config.get("voiceover_script", config["topic"]),
            "cta": config.get("cta", "Follow for daily AI news."),
            "voiceover_duration_sec": config.get("duration_target", 35),
            "section_labels": config.get("section_labels", ["THE NEWS", "SOURCE", "WHY IT MATTERS", "THE TAKE", "CTA"]),
            "key_stat": config.get("key_stat", ""),
            "emphasis_words": config.get("emphasis_words", []),
        }
    else:
        log.info("[1/12] Auto-drafting via Claude...")
        draft = draft_from_topic(config["topic"], config.get("text"))

    duration_sec = int(draft.get("voiceover_duration_sec", config.get("duration_target", 35)))

    # 2. Resolve screenshot
    log.info("[2/12] Resolving screenshot...")
    screenshot_path = resolve_screenshot(config["screenshot"], output_dir)

    # 3. Resolve brand
    log.info("[3/12] Resolving brand...")
    brand = resolve_brand(config["brand"])

    # 4. Generate voiceover
    log.info("[4/12] Generating voiceover (Kokoro TTS)...")
    voiceover_mp3 = generate_voiceover(
        draft["voiceover_script"],
        output_dir / "voiceover.mp3",
        voice=config.get("voice"),
        target_duration_sec=duration_sec,
    )

    # 5. Transcribe captions
    log.info("[5/12] Transcribing word-level captions...")
    words = transcribe_captions(voiceover_mp3, output_dir / "words.json")
    write_srt(words, output_dir / "captions.srt")

    # 6. Pick music
    log.info("[6/12] Selecting music track...")
    music = pick_music(config.get("music_mood", "neutral"))

    # 7. Mix audio
    log.info("[7/12] Mixing audio...")
    mixed_audio = mix_audio(
        voiceover_mp3, music, output_dir / "audio.mp3",
        duration_sec=duration_sec,
    )

    # 8. Stage composition
    log.info("[8/12] Staging HyperFrames composition...")
    work_dir = output_dir / "hyperframes"
    stage_composition(
        template_name=config["template"],
        work_dir=work_dir,
        draft=draft,
        brand=brand,
        words=words,
        screenshot_path=screenshot_path,
        audio_path=mixed_audio,
        duration_sec=duration_sec,
    )

    final_mp4 = output_dir / "final.mp4"

    if not skip_render:
        # 9. Render
        log.info("[9/12] Rendering video (HyperFrames)...")
        silent_video = render_video(work_dir, output_dir / "final-video.mp4")

        # 10. Mux
        log.info("[10/12] Muxing audio + video...")
        mux_final(silent_video, mixed_audio, final_mp4)

        # 11. Thumbnail
        log.info("[11/12] Extracting thumbnail...")
        extract_thumbnail(final_mp4, output_dir / "thumbnail.jpg")
    else:
        log.warning("[render] --skip-render set; skipping steps 9-11")

    # 12. Metadata
    log.info("[12/12] Writing metadata...")
    metadata = {
        "topic": config["topic"],
        "brand": brand["display_name"],
        "template": config["template"],
        "voice": config.get("voice", "af_alloy"),
        "music_mood": config.get("music_mood", "neutral"),
        "music_track": music["relpath"] if music else None,
        "duration_sec": duration_sec,
        "draft": draft,
        "rendered_at": utcnow_iso(),
        "render_time_sec": round(time.time() - started, 2),
    }
    if final_mp4.exists():
        metadata["video_duration_sec"] = round(media_duration_sec(final_mp4), 2)
        metadata["video_size_bytes"] = final_mp4.stat().st_size
    (output_dir / "metadata.json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # Cleanup intermediates
    if not keep_intermediates and final_mp4.exists():
        keep_files = {"final.mp4", "metadata.json", "thumbnail.jpg", "captions.srt"}
        for child in output_dir.iterdir():
            if child.is_dir() or child.name in keep_files:
                continue
            try:
                child.unlink()
            except OSError:
                pass

    elapsed = time.time() - started
    log.info("=" * 60)
    log.info("DONE in %.1fs", elapsed)
    if final_mp4.exists():
        size_mb = final_mp4.stat().st_size / (1024 * 1024)
        log.info("Output: %s (%.2f MB)", final_mp4, size_mb)
    log.info("=" * 60)

    return metadata


# ============================================================================
# CLI
# ============================================================================

def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description="Create a video from a topic + screenshot (YAML config)",
    )
    ap.add_argument(
        "--config", type=Path, required=True,
        help="Path to the YAML config file",
    )
    ap.add_argument(
        "--template", type=str, default=None,
        help="Override template (diy-style | news-reel)",
    )
    ap.add_argument(
        "--output-dir", type=Path, default=None,
        help="Override output directory",
    )
    ap.add_argument(
        "--no-draft", action="store_true",
        help="Skip auto-drafting; expect script fields in config YAML",
    )
    ap.add_argument(
        "--skip-render", action="store_true",
        help="Produce intermediates only (no HyperFrames render)",
    )
    ap.add_argument(
        "--keep-intermediates", action="store_true",
        help="Keep intermediate files after render",
    )
    ap.add_argument(
        "--dry-run", action="store_true",
        help="Validate config and show what would happen, without executing",
    )
    ap.add_argument("--verbose", action="store_true")
    return ap.parse_args()


def main() -> int:
    args = parse_args()
    if args.verbose:
        log.setLevel(logging.DEBUG)

    # Load config
    try:
        config = load_config(args.config.resolve())
    except RuntimeError as e:
        log.error("Config error: %s", e)
        return 2

    # CLI overrides
    if args.template:
        config["template"] = args.template
    if args.output_dir:
        config["output_dir"] = str(args.output_dir)

    # Resolve output dir
    slug = make_slug(config["topic"])
    output_dir = Path(config["output_dir"]) if config.get("output_dir") else (REPO_ROOT / "output" / slug)
    output_dir = output_dir.resolve()

    # Dry run
    if args.dry_run:
        log.info("DRY RUN — config validated successfully")
        log.info("  topic:      %s", config["topic"][:80])
        log.info("  screenshot: %s", config["screenshot"])
        log.info("  brand:      %s", config["brand"])
        log.info("  template:   %s", config["template"])
        log.info("  voice:      %s", config.get("voice", "af_alloy"))
        log.info("  mood:       %s", config.get("music_mood", "neutral"))
        log.info("  output:     %s", output_dir)
        return 0

    log.info("=" * 60)
    log.info("make-video: %s", config["topic"][:60])
    log.info("  brand=%s template=%s output=%s", config["brand"], config["template"], output_dir)
    log.info("=" * 60)

    try:
        make_video(
            config=config,
            output_dir=output_dir,
            skip_render=args.skip_render,
            keep_intermediates=args.keep_intermediates,
            no_draft=args.no_draft,
        )
    except Exception as e:
        log.exception("make-video failed: %s", e)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())

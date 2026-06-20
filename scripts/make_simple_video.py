#!/usr/bin/env python3
"""
make_simple_video.py — Create a video from a screenshot + music file.

No TTS, no captions, no auto-drafting. Two templates available:
  - simple-fade  : screenshot fade-in + Ken Burns drift + watermark + fade-out
  - tweet-frame  : screenshot framed as a gallery exhibit — lifted onto a plinth,
                   accent glow bloom, luminous top-edge line, brand lockup

Usage (config YAML — recommended, full branding control):
    python scripts/make_simple_video.py --config tweet.yaml

    # tweet.yaml:
    #   screenshot: ./tweet.png
    #   music: ./track.mp3
    #   duration: 18
    #   template: tweet-frame
    #   branding:
    #     channel_handle: "@ainewsshorts"
    #     accent_color: "#22d3ee"
    #     background: "aurora-dark"      # aurora-dark | spotlight | grain-mesh | solid-minimal
    #     font: "Bricolage Grotesque"
    #     logo: ./logo.svg               # optional

Usage (CLI flags — quick one-offs, default branding):
    python scripts/make_simple_video.py \
        --screenshot ./my-image.png \
        --music ./track.mp3 \
        --duration 20 \
        --template tweet-frame
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

import yaml  # type: ignore

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from render_helpers import (
    RENDERER_DIR,
    VIDEO_WIDTH,
    VIDEO_HEIGHT,
    VIDEO_FPS,
    AUDIO_SAMPLE_RATE,
    utcnow_iso,
    run_cmd,
    media_duration_sec,
    render_video,
    mux_final,
    extract_thumbnail,
    stage_background,
)

TEMPLATES_DIR = RENDERER_DIR / "templates"
BRANDING_JSON = RENDERER_DIR / "branding.json"

DEFAULT_TEMPLATE = "simple-fade"

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger("simple_video")


def resolve_path(raw: str | Path, base: Path) -> Path:
    """Resolve a path, handling macOS unicode narrow no-break space in filenames.

    Relative paths are resolved against `base` (the config file's directory,
    or CWD for CLI args). Returns the matched path; the literal path if no match.
    """
    p = Path(raw)
    if not p.is_absolute():
        p = (base / p).resolve()
    if p.exists():
        return p
    # Fuzzy match for the macOS  -before-AM/PM gotcha
    if p.parent.is_dir():
        target = unicodedata.normalize("NFC", p.name).replace(" ", " ")
        for cand in p.parent.iterdir():
            cand_norm = unicodedata.normalize("NFC", cand.name).replace(" ", " ")
            if cand_norm == target and cand.is_file():
                return cand
    return p


def prepare_audio(music_path: Path, out_path: Path, duration_sec: int) -> Path:
    """Trim/loop music to duration with fade-in and fade-out."""
    fade_in = 1.0
    fade_out = 2.0
    fade_out_start = max(0, duration_sec - fade_out)

    run_cmd(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(music_path),
            "-af", (
                f"aloop=loop=-1:size=2e9,"
                f"atrim=0:{duration_sec},"
                f"afade=t=in:st=0:d={fade_in},"
                f"afade=t=out:st={fade_out_start}:d={fade_out},"
                f"loudnorm=I=-14:TP=-1:LRA=11"
            ),
            "-ar", str(AUDIO_SAMPLE_RATE),
            "-ac", "2",
            "-c:a", "aac", "-b:a", "192k",
            str(out_path),
        ],
        stage="audio.prepare",
    )
    return out_path


def stage_composition(
    *,
    output_dir: Path,
    screenshot_path: Path,
    duration_sec: int,
    template: str,
    branding: dict[str, Any],
    logo_path: Path | None = None,
) -> Path:
    """Copy template and inject post-data."""
    template_html = TEMPLATES_DIR / template / "index.html"
    if not template_html.exists():
        available = sorted(d.name for d in TEMPLATES_DIR.iterdir() if d.is_dir())
        raise RuntimeError(f"Template {template!r} not found. Available: {available}")

    work_dir = output_dir / "hyperframes"
    work_dir.mkdir(parents=True, exist_ok=True)

    target_index = work_dir / "index.html"
    target_index.write_text(template_html.read_text(encoding="utf-8"), encoding="utf-8")

    # shared dark texture behind the page (templates fall back to flat colour if absent)
    stage_background(work_dir)

    # Copy screenshot
    shutil.copyfile(screenshot_path, work_dir / "source_screenshot.png")

    # Copy logo into the work dir (so it resolves relative to index.html)
    logo_filename = None
    if logo_path and logo_path.exists():
        logo_filename = "logo" + logo_path.suffix
        shutil.copyfile(logo_path, work_dir / logo_filename)

    # Build payload
    payload = {
        "branding": branding,
        "assets": {
            "screenshot": "source_screenshot.png",
            "logo": logo_filename,
        },
        "render": {
            "width": VIDEO_WIDTH,
            "height": VIDEO_HEIGHT,
            "fps": VIDEO_FPS,
            "duration_sec": duration_sec,
        },
    }

    # Replace the post-data block
    payload_json = json.dumps(payload, ensure_ascii=False)
    html = target_index.read_text(encoding="utf-8")

    marker_start = '<script id="post-data" type="application/json">'
    marker_end = "</script>"

    start_idx = html.find(marker_start)
    if start_idx == -1:
        raise RuntimeError("Template lacks a <script id=\"post-data\"> block")

    tag_end = html.find(">", start_idx) + 1
    close_idx = html.find(marker_end, tag_end)
    if close_idx == -1:
        raise RuntimeError("Template post-data block has no closing </script>")

    replacement = f'{marker_start}{payload_json}</script>'
    html = html[:start_idx] + replacement + html[close_idx + len(marker_end):]
    target_index.write_text(html, encoding="utf-8")

    log.info("[stage] OK work_dir=%s template=%s duration=%ds", work_dir, template, duration_sec)
    return work_dir


def load_channel_branding() -> dict[str, Any]:
    """Default branding from renderer/branding.json, mapped to template keys."""
    base: dict[str, Any] = {}
    if BRANDING_JSON.exists():
        raw = json.loads(BRANDING_JSON.read_text(encoding="utf-8"))
        base = {
            "channel_handle": raw.get("channel_handle", "@ainewsshorts"),
            "accent_color": raw.get("accent_color", "#22d3ee"),
            "background": "aurora-dark",
            "font": "Bricolage Grotesque",
            "logo": None,
        }
    return base


def main() -> int:
    ap = argparse.ArgumentParser(description="Screenshot + music → video (simple-fade or tweet-frame)")
    ap.add_argument("--config", type=Path, default=None,
                    help="YAML config (screenshot, music, duration, template, branding)")
    ap.add_argument("--screenshot", type=Path, default=None, help="Path to screenshot image")
    ap.add_argument("--music", type=Path, default=None, help="Path to music file (.mp3/.wav)")
    ap.add_argument("--duration", type=int, default=None, help="Video duration in seconds (default: 20)")
    ap.add_argument("--template", type=str, default=None,
                    help=f"Template name (default: {DEFAULT_TEMPLATE})")
    ap.add_argument("--output", type=Path, default=None, help="Output directory")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    if args.verbose:
        log.setLevel(logging.DEBUG)

    # ---- Gather config from YAML and/or CLI flags --------------------------
    cfg: dict[str, Any] = {}
    base_dir = Path.cwd()
    if args.config:
        config_path = args.config.resolve()
        if not config_path.exists():
            log.error("Config file not found: %s", config_path)
            return 2
        cfg = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if not isinstance(cfg, dict):
            log.error("Config must be a YAML mapping")
            return 2
        base_dir = config_path.parent  # relative paths resolve against the config file

    # CLI flags override YAML values
    screenshot_ref = args.screenshot or cfg.get("screenshot")
    music_ref = args.music or cfg.get("music")
    duration = args.duration or cfg.get("duration") or 20
    template = args.template or cfg.get("template") or DEFAULT_TEMPLATE

    if not screenshot_ref:
        log.error("No screenshot provided (set 'screenshot' in config or pass --screenshot)")
        return 2
    if not music_ref:
        log.error("No music provided (set 'music' in config or pass --music)")
        return 2

    # ---- Resolve + validate paths ------------------------------------------
    screenshot = resolve_path(screenshot_ref, base_dir if args.config else Path.cwd())
    music = resolve_path(music_ref, base_dir if args.config else Path.cwd())
    if not screenshot.exists():
        log.error("Screenshot not found: %s", screenshot_ref)
        return 2
    if not music.exists():
        log.error("Music file not found: %s", music_ref)
        return 2
    if duration < 5 or duration > 60:
        log.error("Duration must be 5-60 seconds, got %d", duration)
        return 2

    # ---- Resolve branding (channel default <- YAML override) ---------------
    branding = load_channel_branding()
    branding.update(cfg.get("branding") or {})
    logo_path = None
    if branding.get("logo"):
        logo_path = resolve_path(branding["logo"], base_dir if args.config else Path.cwd())
        if not logo_path.exists():
            log.warning("logo not found at %s; skipping", branding["logo"])
            logo_path = None

    output_dir = (args.output or cfg.get("output") and Path(cfg["output"])
                  or REPO_ROOT / "output" / template).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    started = time.time()
    log.info("=" * 60)
    log.info("simple-video [%s]: %s + %s → %ds", template, screenshot.name, music.name, duration)
    log.info("  branding: handle=%s accent=%s bg=%s",
             branding.get("channel_handle"), branding.get("accent_color"), branding.get("background"))
    log.info("  output: %s", output_dir)
    log.info("=" * 60)

    # 1. Prepare audio (trim/loop + fades + loudnorm)
    log.info("[1/4] Preparing audio...")
    audio_path = prepare_audio(music, output_dir / "audio.m4a", duration)

    # 2. Stage composition
    log.info("[2/4] Staging composition...")
    work_dir = stage_composition(
        output_dir=output_dir,
        screenshot_path=screenshot,
        duration_sec=duration,
        template=template,
        branding=branding,
        logo_path=logo_path,
    )

    # 3. Render
    log.info("[3/4] Rendering video...")
    silent_video = render_video(work_dir, output_dir / "silent.mp4")

    # 4. Mux
    log.info("[4/4] Muxing audio + video...")
    final_mp4 = mux_final(silent_video, audio_path, output_dir / "final.mp4")

    # Thumbnail
    extract_thumbnail(final_mp4, output_dir / "thumbnail.jpg")

    # Cleanup intermediates
    for f in (output_dir / "silent.mp4", output_dir / "audio.m4a"):
        try:
            f.unlink()
        except OSError:
            pass

    elapsed = time.time() - started
    size_mb = final_mp4.stat().st_size / (1024 * 1024)
    log.info("=" * 60)
    log.info("DONE in %.1fs → %s (%.2f MB)", elapsed, final_mp4, size_mb)
    log.info("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())

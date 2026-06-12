#!/usr/bin/env python3
"""
make_simple_video.py — Create a video from a screenshot + music file.

No TTS, no captions, no auto-drafting. Just:
  - Screenshot with fade-in + Ken Burns drift
  - Music with fade-in/fade-out
  - Channel watermark
  - Fade to black

Usage:
    python scripts/make_simple_video.py \
        --screenshot ./my-image.png \
        --music ./track.mp3 \
        --duration 20

    python scripts/make_simple_video.py \
        --screenshot ./my-image.png \
        --music ./track.mp3 \
        --duration 25 \
        --output output/my-video
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import time
from pathlib import Path
from typing import Any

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
)

TEMPLATES_DIR = RENDERER_DIR / "templates"
BRANDING_JSON = RENDERER_DIR / "branding.json"

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger("simple_video")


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
) -> Path:
    """Copy template and inject post-data."""
    template_html = TEMPLATES_DIR / "simple-fade" / "index.html"
    if not template_html.exists():
        raise RuntimeError(f"Template not found: {template_html}")

    work_dir = output_dir / "hyperframes"
    work_dir.mkdir(parents=True, exist_ok=True)

    target_index = work_dir / "index.html"
    target_index.write_text(template_html.read_text(encoding="utf-8"), encoding="utf-8")

    # Copy screenshot
    shutil.copyfile(screenshot_path, work_dir / "source_screenshot.png")

    # Load branding
    branding = {}
    if BRANDING_JSON.exists():
        branding = json.loads(BRANDING_JSON.read_text(encoding="utf-8"))

    # Build payload
    payload = {
        "branding": branding,
        "assets": {"screenshot": "source_screenshot.png"},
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

    log.info("[stage] OK work_dir=%s duration=%ds", work_dir, duration_sec)
    return work_dir


def main() -> int:
    ap = argparse.ArgumentParser(description="Screenshot + music → video (simple fade)")
    ap.add_argument("--screenshot", type=Path, required=True, help="Path to screenshot image")
    ap.add_argument("--music", type=Path, required=True, help="Path to music file (.mp3/.wav)")
    ap.add_argument("--duration", type=int, default=20, help="Video duration in seconds (default: 20)")
    ap.add_argument("--output", type=Path, default=None, help="Output directory (default: output/simple-fade/)")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    if args.verbose:
        log.setLevel(logging.DEBUG)

    # Validate inputs — handle macOS unicode narrow no-break space in filenames
    screenshot = args.screenshot
    if not screenshot.exists() and screenshot.parent.is_dir():
        import unicodedata
        target_norm = unicodedata.normalize("NFC", screenshot.name).replace(" ", " ")
        for candidate in screenshot.parent.iterdir():
            candidate_norm = unicodedata.normalize("NFC", candidate.name).replace(" ", " ")
            if candidate_norm == target_norm and candidate.is_file():
                screenshot = candidate
                break
    if not screenshot.exists():
        log.error("Screenshot not found: %s", args.screenshot)
        return 2
    args.screenshot = screenshot
    if not args.music.exists():
        log.error("Music file not found: %s", args.music)
        return 2
    if args.duration < 5 or args.duration > 60:
        log.error("Duration must be 5-60 seconds, got %d", args.duration)
        return 2

    output_dir = (args.output or REPO_ROOT / "output" / "simple-fade").resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    started = time.time()
    log.info("=" * 60)
    log.info("simple-video: %s + %s → %ds video", args.screenshot.name, args.music.name, args.duration)
    log.info("  output: %s", output_dir)
    log.info("=" * 60)

    # 1. Prepare audio (trim/loop + fades + loudnorm)
    log.info("[1/4] Preparing audio...")
    audio_path = prepare_audio(args.music, output_dir / "audio.m4a", args.duration)

    # 2. Stage composition
    log.info("[2/4] Staging composition...")
    work_dir = stage_composition(
        output_dir=output_dir,
        screenshot_path=args.screenshot.resolve(),
        duration_sec=args.duration,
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

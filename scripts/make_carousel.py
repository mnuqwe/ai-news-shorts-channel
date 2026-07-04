#!/usr/bin/env python3
"""
make_carousel.py — Build Instagram carousel media (1080x1080 square).

Three kinds, selected by flag / `kind:` in YAML (default is the cover):

  COVER (carousel-cover / carousel-static) — the scroll-stopping first slide.
    media-above-headline. Animated by default; --static freezes it.
  SLIDE (carousel-slide) — an inner swipeable content page.
    text-above-media. Text is always frozen.
  SCREENSHOT (carousel-screenshot) — present a provided screenshot as-is
    (a tweet/article), framed + branded. Frozen; no content block needed.

Media routing (all kinds): an image cover → still cover.png; a video cover, or
an animated cover, → cover.mp4 with a music bed.

Aspect ratio (all kinds): `ratio:` in YAML or --ratio. square|1:1 (default 1080x1080),
portrait|4:5 (1080x1350), vertical|9:16|story|reel (1080x1920). Keep every slide in
one carousel on the same ratio.

Usage:
    # animated cover
    python scripts/make_carousel.py --config examples/carousel.yaml
    # frozen cover
    python scripts/make_carousel.py --config examples/carousel.yaml --static
    # inner slide
    python scripts/make_carousel.py --config examples/carousel-slide.yaml --slide
    # screenshot as-is
    python scripts/make_carousel.py --config examples/carousel-screenshot.yaml --screenshot

Cover config YAML:
    slides_dir: ./carousel-slides   # folder containing 01.png/.jpg/.mp4
    music: ./track.mp3
    duration: 8
    mode: static                    # optional; same as --static
    brand:
      name: "EVOLVING AI"           # kicker text; trailing short token -> [chip]
      accent_color: "#2e7d5b"
      logo: ./logo.png              # optional; circular badge (else wordmark)
    cover:
      headline: "THIS 22-YEAR-OLD GRADUATE STUDENT BUILT A PIRATE WEBSITE..."
      hook: "SWIPE FOR MORE"

Slide config YAML:
    kind: slide                     # same as --slide
    slides_dir: ./slide-media       # 01.png/.jpg -> still; 01.mp4/.mov -> video
    music: ./track.mp3              # optional; only used for video media
    duration: 5
    brand:
      name: "Evolving AI"           # lockup display name
      handle: "@evolving.ai"        # @handle under the name
      verified: true                # show the blue verified seal
      accent_color: "#2e7d5b"
      logo: ./logo.png              # optional circular badge (else wordmark)
    slide:
      body:                         # array of paragraphs, or one string
        - "First paragraph..."
        - "Second paragraph..."

Screenshot config YAML:
    kind: screenshot                # same as --screenshot
    slides_dir: ./screenshot-media  # 01.png/.jpg -> still; 01.mp4/.mov -> video
    music: ./track.mp3              # optional; only used for video media
    duration: 5
    brand:
      name: "Evolving AI"
      handle: "@evolving.ai"
      verified: true
      accent_color: "#2e7d5b"
      logo: ./logo.png              # optional circular badge (else wordmark)
    # no content block — the screenshot itself carries all the content

Paths resolve relative to the config file's directory.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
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
    AUDIO_SAMPLE_RATE,
    VIDEO_FPS,
    run_cmd,
    render_video,
    mux_final,
    extract_thumbnail,
)

TEMPLATES_DIR = RENDERER_DIR / "templates"
TEMPLATE_ANIMATED = "carousel-cover"
TEMPLATE_STATIC = "carousel-static"
TEMPLATE_SLIDE = "carousel-slide"
TEMPLATE_REEL = "carousel-reel"
TEMPLATE_SCREENSHOT = "carousel-screenshot"
IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")
VIDEO_EXTS = (".mp4", ".mov", ".webm", ".m4v")

# Aspect ratios — all Instagram formats are 1080 wide; only the height changes.
# Keys are the accepted `ratio:` YAML values (and CLI synonyms).
RATIOS: dict[str, tuple[int, int]] = {
    "square": (1080, 1080), "1:1": (1080, 1080),
    "portrait": (1080, 1350), "4:5": (1080, 1350),
    "vertical": (1080, 1920), "9:16": (1080, 1920),
    "story": (1080, 1920), "reel": (1080, 1920),
}
DEFAULT_RATIO = "square"


def resolve_ratio(raw: str | None) -> tuple[int, int] | None:
    """Map a `ratio:` value (e.g. 'square', '9:16', 'portrait') to (width, height).

    Returns None for an unknown value so the caller can error with the valid set.
    """
    key = str(raw or DEFAULT_RATIO).strip().lower()
    return RATIOS.get(key)

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger("carousel")


def resolve_path(raw: str | Path, base: Path) -> Path:
    """Resolve a path against base, handling macOS unicode narrow no-break space."""
    p = Path(raw)
    if not p.is_absolute():
        p = (base / p).resolve()
    if p.exists():
        return p
    if p.parent.is_dir():
        target = unicodedata.normalize("NFC", p.name).replace(" ", " ")
        for cand in p.parent.iterdir():
            if unicodedata.normalize("NFC", cand.name).replace(" ", " ") == target:
                return cand
    return p


def find_slide(slides_dir: Path, index: int) -> Path | None:
    """Find slide media NN.<ext> (zero-padded), image or video, in slides_dir."""
    exts = IMG_EXTS + VIDEO_EXTS
    for stem in (f"{index:02d}", str(index)):
        for ext in exts:
            cand = slides_dir / f"{stem}{ext}"
            if cand.exists():
                return cand
    return None


def is_video(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXTS


def count_slides(slides_dir: Path) -> int:
    n = 0
    for i in range(1, 21):
        if find_slide(slides_dir, i):
            n = i
        else:
            break
    return n


def prepare_audio(music_path: Path, out_path: Path, duration_sec: int) -> Path:
    """Trim/loop music to duration with fade-in/out + loudnorm."""
    fade_out_start = max(0, duration_sec - 1.5)
    run_cmd(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(music_path),
            "-af", (
                f"aloop=loop=-1:size=2e9,"
                f"atrim=0:{duration_sec},"
                f"afade=t=in:st=0:d=0.8,"
                f"afade=t=out:st={fade_out_start}:d=1.5,"
                f"loudnorm=I=-14:TP=-1:LRA=11"
            ),
            "-ar", str(AUDIO_SAMPLE_RATE), "-ac", "2",
            "-c:a", "aac", "-b:a", "192k",
            str(out_path),
        ],
        stage="audio.prepare",
    )
    return out_path


def stage_cover(
    *,
    output_dir: Path,
    media_path: Path,
    logo_path: Path | None,
    brand: dict[str, Any],
    content_key: str,
    content: dict[str, Any],
    total_slides: int,
    duration_sec: int,
    template_name: str,
    media_is_video: bool,
    width: int,
    height: int,
) -> Path:
    """Copy the chosen carousel template + media into a work dir and inject post-data.

    `content_key` selects the payload block the template reads: "cover" for the
    cover templates (headline + hook) or "slide" for the inner-slide template
    (body paragraphs).

    (width, height) set the canvas size. HyperFrames reads the canvas dimensions
    from the stage's static data-width/data-height attributes at parse time, so we
    rewrite those here (JS can't change them); the templates lay out fluidly and
    read the same dims from the post-data render block.
    """
    template_html = TEMPLATES_DIR / template_name / "index.html"
    if not template_html.exists():
        raise RuntimeError(f"Template not found: {template_html}")

    work_dir = output_dir / "hyperframes"
    work_dir.mkdir(parents=True, exist_ok=True)

    target_index = work_dir / "index.html"
    target_index.write_text(template_html.read_text(encoding="utf-8"), encoding="utf-8")

    # media (keep original extension info but normalize filename)
    media_ext = media_path.suffix.lower() or ".png"
    media_filename = "cover_media" + media_ext
    shutil.copyfile(media_path, work_dir / media_filename)

    logo_filename = None
    if logo_path and logo_path.exists():
        logo_filename = "logo" + (logo_path.suffix.lower() or ".png")
        shutil.copyfile(logo_path, work_dir / logo_filename)

    payload = {
        "brand": brand,
        content_key: content,
        "total_slides": total_slides,
        "assets": {
            "media": media_filename,
            "media_is_video": media_is_video,
            "logo": logo_filename,
        },
        "render": {"width": width, "height": height, "fps": 30, "duration_sec": duration_sec},
    }

    payload_json = json.dumps(payload, ensure_ascii=False)
    html = target_index.read_text(encoding="utf-8")

    # Set the canvas size on the stage element (read by HyperFrames at parse time).
    html = re.sub(r'(data-width=")\d+(")', rf'\g<1>{width}\g<2>', html, count=1)
    html = re.sub(r'(data-height=")\d+(")', rf'\g<1>{height}\g<2>', html, count=1)

    # Set the clip/stage durations in the STATIC attributes too. HyperFrames reads
    # data-duration at parse time, so the boot script's runtime rewrite to D alone
    # is not enough — without this the canvas uses the template's literal default
    # (e.g. 5s), truncating a longer request and offsetting clip timelines.
    html = re.sub(r'(data-duration=")[\d.]+(")', rf'\g<1>{duration_sec}\g<2>', html)

    marker_start = '<script id="post-data" type="application/json">'
    marker_end = "</script>"
    start_idx = html.find(marker_start)
    if start_idx == -1:
        raise RuntimeError("Template lacks a <script id=\"post-data\"> block")
    tag_end = html.find(">", start_idx) + 1
    close_idx = html.find(marker_end, tag_end)
    if close_idx == -1:
        raise RuntimeError("Template post-data block has no closing </script>")
    html = html[:start_idx] + f'{marker_start}{payload_json}</script>' + html[close_idx + len(marker_end):]
    target_index.write_text(html, encoding="utf-8")

    log.info("[stage] OK media=%s logo=%s dots=%d", media_filename, logo_filename, total_slides)
    return work_dir


def main() -> int:
    ap = argparse.ArgumentParser(description="Build an IG carousel cover or inner slide")
    ap.add_argument("--config", type=Path, required=True, help="YAML config")
    ap.add_argument("--output", type=Path, default=None, help="Output dir (default: output/carousel/)")
    ap.add_argument("--static", action="store_true",
                    help="Frozen cover (no animation). Image media → PNG; video media → MP4 with frozen overlays.")
    ap.add_argument("--slide", action="store_true",
                    help="Inner carousel slide (text-above-media). Text is always frozen; "
                         "image media → PNG, video media → MP4. Reads 'slide.body'.")
    ap.add_argument("--reel", action="store_true",
                    help="Reel slide (9:16 safe-area layout: text lifted up, no footer/pill, "
                         "shorter media card). Same 'slide' payload as --slide.")
    ap.add_argument("--screenshot", action="store_true",
                    help="Present a provided screenshot AS-IS, framed + branded. Frozen; "
                         "image media → PNG, video media → MP4. No content block needed.")
    ap.add_argument("--ratio", default=None,
                    help="Aspect ratio: square|1:1 (default), portrait|4:5, vertical|9:16|story|reel. "
                         "Overrides `ratio:` in the config.")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    if args.verbose:
        log.setLevel(logging.DEBUG)

    config_path = args.config.resolve()
    if not config_path.exists():
        log.error("Config not found: %s", config_path)
        return 2
    cfg = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    if not isinstance(cfg, dict):
        log.error("Config must be a YAML mapping")
        return 2
    base = config_path.parent

    # Kind: cover (default) | slide | reel | screenshot. Set via flag or `kind:` in YAML.
    kind_yaml = str(cfg.get("kind", "")).lower()
    if args.screenshot or kind_yaml == "screenshot":
        kind = "screenshot"
    elif args.reel or kind_yaml == "reel":
        kind = "reel"
    elif args.slide or kind_yaml == "slide":
        kind = "slide"
    else:
        kind = "cover"

    # Mode: --static flag OR `mode: static` in YAML. Slides and screenshots are
    # always frozen, so they follow the same image→PNG / video→MP4 routing as
    # static covers.
    static_mode = (kind in ("slide", "reel", "screenshot")) or args.static \
        or kind_yaml == "static" or str(cfg.get("mode", "")).lower() == "static"

    # Aspect ratio: --ratio flag OR `ratio:` in YAML (default square 1080x1080).
    ratio_raw = args.ratio if args.ratio is not None else cfg.get("ratio")
    dims = resolve_ratio(ratio_raw)
    if dims is None:
        log.error("unknown ratio %r; valid: %s", ratio_raw, ", ".join(sorted(RATIOS)))
        return 2
    width, height = dims

    # slides dir + cover media
    slides_dir = resolve_path(cfg.get("slides_dir", "./carousel-slides"), base)
    if not slides_dir.is_dir():
        log.error("slides_dir not found: %s", slides_dir)
        return 2
    cover_media = find_slide(slides_dir, 1)
    if not cover_media:
        log.error("No cover media (01.png/.jpg/.mp4) found in %s", slides_dir)
        return 2
    media_is_video = is_video(cover_media)

    # In static mode: image → still PNG (no audio); video → MP4 (music optional).
    # In animated mode: always MP4 with music (required).
    needs_audio = (not static_mode) or media_is_video
    music = None
    music_ref = cfg.get("music")
    if music_ref:
        music = resolve_path(music_ref, base)
        if not music.exists():
            log.warning("Music not found: %s; proceeding without", music_ref)
            music = None
    if needs_audio and not music and not static_mode:
        log.error("config 'music' is required for animated covers")
        return 2

    duration = int(cfg.get("duration", 8 if not static_mode else 5))
    if duration < 2 or duration > 30:
        log.error("duration must be 2-30s, got %d", duration)
        return 2

    brand = cfg.get("brand") or {}

    # Content block differs by kind: covers read cover.headline; slides read
    # slide.body; screenshots carry all content in the image itself (no block).
    if kind == "screenshot":
        content_key = "screenshot"
        content = cfg.get("screenshot") if isinstance(cfg.get("screenshot"), dict) else {}
    elif kind in ("slide", "reel"):
        content_key = "slide"
        content = cfg.get("slide") or {}
        body = content.get("body")
        if isinstance(body, str):
            body = [p.strip() for p in body.split("\n\n") if p.strip()]
        content["body"] = body or []
        heading = (content.get("heading") or "").strip()
        # A slide needs at least one of: a bold heading, or body sentences.
        if not content["body"] and not heading:
            log.error("config 'slide' needs a 'heading' and/or 'body' (string or list of paragraphs)")
            return 2
    else:
        content_key = "cover"
        content = cfg.get("cover") or {}
        if not content.get("headline"):
            log.error("config 'cover.headline' is required")
            return 2

    total_slides = int(cfg.get("total_slides") or count_slides(slides_dir) or 7)

    logo_path = None
    if brand.get("logo"):
        logo_path = resolve_path(brand["logo"], base)
        if not logo_path.exists():
            log.warning("logo not found at %s; using wordmark badge", brand["logo"])
            logo_path = None

    output_dir = (args.output or REPO_ROOT / "output" / "carousel").resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    if kind == "screenshot":
        template_name = TEMPLATE_SCREENSHOT
    elif kind == "reel":
        template_name = TEMPLATE_REEL
    elif kind == "slide":
        template_name = TEMPLATE_SLIDE
    elif static_mode:
        template_name = TEMPLATE_STATIC
    else:
        template_name = TEMPLATE_ANIMATED
    is_still_image = static_mode and not media_is_video

    started = time.time()
    log.info("=" * 60)
    log.info("%s: %s%s → %s",
             template_name, cover_media.name,
             f" + {music.name}" if music else "",
             "PNG (still)" if is_still_image else "MP4")
    log.info("  brand=%s accent=%s dots=%d static=%s video=%s ratio=%dx%d",
             brand.get("name"), brand.get("accent_color"), total_slides,
             static_mode, media_is_video, width, height)
    log.info("  output: %s", output_dir)
    log.info("=" * 60)

    # Audio (only when we'll produce a video and have music)
    audio_path = None
    if not is_still_image and music:
        log.info("[1/4] Preparing audio...")
        audio_path = prepare_audio(music, output_dir / "audio.m4a", duration)

    log.info("[2/4] Staging %s...", kind)
    work_dir = stage_cover(
        output_dir=output_dir,
        media_path=cover_media,
        logo_path=logo_path,
        brand=brand,
        content_key=content_key,
        content=content,
        total_slides=total_slides,
        duration_sec=duration,
        template_name=template_name,
        media_is_video=media_is_video,
        width=width,
        height=height,
    )

    log.info("[3/4] Rendering...")
    silent = render_video(work_dir, output_dir / "silent.mp4")

    if is_still_image:
        # Export a single frame as the cover PNG (no audio).
        # Grab from LATE in the clip, not the start: HyperFrames ramps the
        # composition in over the first frames, so an early grab catches the
        # hook (and other overlays) mid-fade-in and looks dim. A frame near the
        # end is fully composited.
        log.info("[4/4] Exporting still PNG...")
        cover_png = output_dir / "cover.png"
        grab_at = max(0.2, duration - 0.3)
        run_cmd(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-ss", f"{grab_at:.2f}", "-i", str(silent),
                "-frames:v", "1", str(cover_png),
            ],
            stage="still.export",
        )
        final_out = cover_png
    else:
        log.info("[4/4] Finalizing video...")
        cover_mp4 = output_dir / "cover.mp4"

        # Fix: static-video covers have a HyperFrames compositor ramp that dims
        # the text overlays during early frames. Since the overlays are frozen (no
        # animation), the last frame has them fully bright. We extract the last
        # frame's text region (bottom 32%) and bake it onto every video frame so
        # the hook/headline/kicker are bright from t=0. The top 68% (video media)
        # plays through unmodified.
        if static_mode:
            overlay_png = output_dir / "overlay_ref.png"
            text_pct = 32   # bottom 32% = text zone (kicker + headline + hook)
            grab_at = max(0.5, duration - 0.3)
            run_cmd(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-ss", f"{grab_at:.2f}", "-i", str(silent),
                    "-frames:v", "1", str(overlay_png),
                ],
                stage="overlay.extract",
            )
            patched = output_dir / "patched.mp4"
            run_cmd(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(silent), "-i", str(overlay_png),
                    "-filter_complex",
                    f"[1:v]crop=iw:ih*{text_pct}/100:0:ih*{100-text_pct}/100[txt];"
                    f"[0:v][txt]overlay=0:H*{100-text_pct}/100",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-preset", "medium", "-crf", "20",
                    "-r", str(VIDEO_FPS),
                    str(patched),
                ],
                stage="overlay.bake",
            )
            silent = patched

        if audio_path:
            mux_final(silent, audio_path, cover_mp4, expect_width=width, expect_height=height)
        else:
            shutil.copyfile(silent, cover_mp4)
        extract_thumbnail(cover_mp4, output_dir / "cover_thumb.jpg")
        final_out = cover_mp4

    for f in (output_dir / "silent.mp4", output_dir / "audio.m4a"):
        try:
            f.unlink()
        except OSError:
            pass

    elapsed = time.time() - started
    size_mb = final_out.stat().st_size / (1024 * 1024)
    log.info("=" * 60)
    log.info("DONE in %.1fs → %s (%.2f MB)", elapsed, final_out, size_mb)
    log.info("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())

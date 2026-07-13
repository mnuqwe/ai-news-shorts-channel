#!/usr/bin/env python3
"""
make_grouped_carousel.py — Build a multi-slide Instagram carousel from N media
files, each with its own title line, plus a themed cover.

Use this when you have several posts/videos that share a theme (e.g. "Awesome
things people built with Claude Fable") and want ONE swipeable carousel:

    slide 1 (cover)   — big themed headline over the first clip's thumbnail
    slide 2..N        — title line on top, the actual video playing below, branded

Each inner slide is rendered through the existing `carousel-slide` template
(title-above-media), so videos play with frozen branding + caption overlays.
The cover uses `carousel-static`.

Usage
-----
Inline (titles default to filenames if omitted):

    python scripts/make_grouped_carousel.py \\
        --title "Awesome Things People Built With Claude Fable" \\
        --media a.mp4 b.mp4 c.mp4 \\
        --slide-titles "Minecraft from scratch" "Tetris x Racing" "3D in Blender" \\
        --ratio square \\
        --output output/fable_carousel

From a YAML manifest (cleaner for many slides):

    python scripts/make_grouped_carousel.py --config group.yaml

    # group.yaml
    title: "Awesome Things People Built With Claude Fable"
    hook: "SOURCE LINKED. DECIDE FOR YOURSELF."   # optional cover sub-line
    ratio: square                                  # square|portrait|vertical
    output: output/fable_carousel
    music: ./bed.mp3                               # optional; looped under each video slide
    brand:                                         # optional; sensible BinaryFeed defaults
      name: BinaryFeed
      handle: "@binaryfeed"
      accent_color: "#E91E63"
      verified: true
    slides:
      - media: a.mp4
        title: "Minecraft, from scratch"      # short bold heading
        fit: auto                              # crop | blur | auto (default auto)
        body:                                  # 2-3 supporting sentences (optional)
          - "An entire voxel world built in a weekend."
          - "Terrain, mobs, and crafting, all hand-coded."
      - media: b.mp4
        title: "Tetris x Racing"
        body: "Two arcade classics fused into one mashup."

Output (in --output dir):
    cover.png          — themed cover (slide 1)
    slide_2.mp4 …       — one per inner slide (or .png for image media)
    manifest.json      — ordered list of the produced files
    .render_cache.json — per-slide input fingerprints for incremental re-renders

Incremental re-render: by default a re-render into an existing output dir only
re-renders the cover/slides whose inputs changed (text, media, ratio, brand,
fit, duration) and reuses the rest — so editing one slide re-renders just that
slide. Pass --force (a.k.a. --no-reuse) to rebuild everything.

Paths in a YAML manifest resolve relative to the manifest file.
The cover badge logo (dark/light) is auto-picked from assets/brands/binaryfeed/
based on the cover thumbnail's brightness, matching the autopilot pipeline.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import yaml  # type: ignore

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

MAKE_CAROUSEL = REPO_ROOT / "scripts" / "make_carousel.py"
TEMPLATES_DIR = REPO_ROOT / "renderer" / "templates"
SLIDE_TEMPLATE = "carousel-slide"
PYTHON = sys.executable
VIDEO_EXTS = (".mp4", ".mov", ".webm", ".m4v")
IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")

# Auto-fit: crop a slide's media to fill the card only when cropping discards no
# more than this fraction of the frame; beyond it, blur-fill instead. Tuned so a
# square target crops square/4:5 clips and blur-fills portrait/landscape.
CROP_LOSS_MAX = 0.20

# Chroma key used to mark the media card while rendering the static plate, so we
# can detect its exact rounded rect and key it out when compositing.
CHROMA = (0, 255, 0)            # pure green
CHROMA_HEX = "0x00FF00"
CARD_BG = "0x161619"           # carousel-slide media-wrap background (letterbox bars)
PAGE_BG = "0x0a0a0b"           # carousel-slide page background

COVER_VIDEO_SECONDS = 10       # a video cover plays the clip's first N seconds

RATIO_DIMS: dict[str, tuple[int, int]] = {
    "square": (1080, 1080), "1:1": (1080, 1080),
    "portrait": (1080, 1350), "4:5": (1080, 1350),
    "vertical": (1080, 1920), "9:16": (1080, 1920),
    "story": (1080, 1920), "reel": (1080, 1920),
}

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger("grouped-carousel")

DEFAULT_BRAND = {
    "name": "BinaryFeed",
    "handle": "@binaryfeed",
    "accent_color": "#E91E63",
    "verified": True,
}

# BinaryFeed channel logo (gradient-ring newspaper mark on a dark ground). In the
# Design-System layout the logo always sits top-left on the black canvas, so we
# use the dark-ground variant directly rather than the old brightness-based
# dark/light picker (which chose an overlay color based on the media).
BINARYFEED_LOGO = REPO_ROOT / "assets" / "brands" / "binaryfeed" / "logo-dark.png"


def _channel_logo() -> str:
    """Absolute path to the BinaryFeed channel logo, or '' if missing."""
    return str(BINARYFEED_LOGO) if BINARYFEED_LOGO.exists() else ""


def _is_video(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXTS


def decide_fit(clip_w, clip_h, target_w, target_h, override=None) -> str:
    """Decide how one slide's media fits the card: "crop" or "blur".

    crop  → scale to fill the card, cropping whatever overflows.
    blur  → show the whole frame sharp, centered, over a blurred blown-up fill.

    `override` of "crop"/"blur" forces the result; None or "auto" auto-decides
    by crop-loss (the fraction of the frame a crop-to-fill would discard).
    Unknown clip dimensions (probe failed) → "blur" — never crop blind."""
    if override in ("crop", "blur"):
        return override
    if not clip_w or not clip_h:
        return "blur"
    clip_r = clip_w / clip_h
    targ_r = target_w / target_h
    lo, hi = sorted((clip_r, targ_r))
    crop_loss = 1 - lo / hi
    return "crop" if crop_loss <= CROP_LOSS_MAX else "blur"


def _media_duration(path: Path) -> float | None:
    """Probe a media file's duration in seconds via ffprobe; None if unknown."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, timeout=15,
        )
        val = out.stdout.strip()
        return float(val) if val else None
    except Exception:  # noqa: BLE001 — ffprobe missing / unparseable
        return None


def _probe_dimensions(path: Path) -> tuple[int | None, int | None]:
    """Probe a media file's pixel (width, height) via ffprobe; (None, None) if
    unknown. Used to auto-decide crop vs blur-fill for a slide's media."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "quiet", "-select_streams", "v:0",
             "-show_entries", "stream=width,height",
             "-of", "csv=p=0:s=x", str(path)],
            capture_output=True, text=True, timeout=15,
        )
        dims = out.stdout.strip().split("x")
        if len(dims) == 2 and dims[0].isdigit() and dims[1].isdigit():
            return int(dims[0]), int(dims[1])
    except Exception:  # noqa: BLE001 — ffprobe missing / unparseable
        pass
    return (None, None)


def _slide_duration(media: Path, requested: int | None) -> int:
    """Clamp a slide's duration to make_carousel's 2-30s window.

    For video: use the requested value, else the media's own length, else 15.
    For images: a short hold (requested or 6s).
    """
    if _is_video(media):
        base = requested if requested else _media_duration(media) or 15
    else:
        base = requested if requested else 6
    return max(2, min(30, int(base)))


def _extract_thumbnail(video: Path, dest: Path, at_sec: float = 3.0) -> bool:
    """Grab a representative frame from a video as a PNG. Returns success."""
    for ss in (at_sec, 1.0, 0.0):
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
             "-ss", f"{ss:.2f}", "-i", str(video),
             "-frames:v", "1", "-q:v", "2", str(dest)],
            capture_output=True, timeout=30,
        )
        if dest.exists() and dest.stat().st_size > 0:
            return True
    return False


def _video_duration(video: Path) -> float:
    """Duration in seconds via ffprobe (0.0 on failure)."""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(video)],
            capture_output=True, text=True, timeout=30,
        )
        return float(r.stdout.strip())
    except (ValueError, subprocess.SubprocessError, OSError):
        return 0.0


def _resolve_cover_logo(thumbnail: Path) -> tuple[str, str]:
    """Reuse the autopilot pipeline's brightness-based dark/light logo picker."""
    try:
        from scripts.pipeline.engine import _resolve_logo
        return _resolve_logo(str(thumbnail))
    except Exception:  # noqa: BLE001 — engine import optional; fall back to no badge
        return ("", "hidden")


def _run_make_carousel(config_path: Path, output_dir: Path, kind_flag: str,
                       ratio: str) -> Path | None:
    """Invoke make_carousel.py for one cover/slide. Returns the produced media
    file (cover.png or cover.mp4), or None on failure."""
    output_dir.mkdir(parents=True, exist_ok=True)
    cmd = [PYTHON, str(MAKE_CAROUSEL), "--config", str(config_path),
           "--output", str(output_dir), "--ratio", ratio]
    if kind_flag:
        cmd.append(kind_flag)
    result = subprocess.run(cmd, capture_output=True, text=True,
                            cwd=str(REPO_ROOT), timeout=300)
    if result.returncode != 0:
        tail = (result.stdout or result.stderr or "").strip().splitlines()
        detail = " | ".join(tail[-3:]) if tail else "no output"
        log.error("make_carousel failed (%s): %s", kind_flag or "cover", detail)
        return None
    # make_carousel writes cover.png (still) or cover.mp4 (video)
    for name in ("cover.mp4", "cover.png"):
        produced = output_dir / name
        if produced.exists():
            return produced
    return None


def _stage_single_media(media: Path, work_slides_dir: Path) -> None:
    """Place one media file as 01.<ext> in a fresh slides dir for make_carousel."""
    if work_slides_dir.exists():
        shutil.rmtree(work_slides_dir)
    work_slides_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(media, work_slides_dir / f"01{media.suffix.lower()}")


# ============================================================================
# FAST PATH — composite a video into the carousel-slide layout with ffmpeg
# instead of capturing every frame through the headless browser.
#
# The slide overlay (title + lockup) is FROZEN, so we render it ONCE as a still
# "plate" via make_carousel.py with a chroma-green stand-in image in the media
# card. We detect the card's exact rounded rect from that plate, then ffmpeg:
#   1. scales the real video to "contain" inside the card (letterboxed on CARD_BG)
#   2. rounds the card corners to match the template (28px radius)
#   3. lays the video into the card rect, then overlays the plate (green keyed out)
# This is ~10-20x faster than a frame-by-frame browser capture and pixel-identical
# because the overlay never animates.
# ============================================================================

def _render_slide_plate(*, title: str, body: list[str], brand: dict[str, Any],
                        total_slides: int, ratio: str, work: Path, slot: int,
                        category: str = "", page_index: int = 0,
                        kind_flag: str = "--slide") -> Path | None:
    """Render the static slide overlay as a single PNG, with the media card
    filled chroma-green (a 1x1 green PNG scaled to fill). Returns the plate path.

    `kind_flag` selects the make_carousel template: "--slide" (carousel inner
    slide, default) or "--reel" (9:16 reel-safe layout: text lifted, shorter
    card). The reel plate's card is smaller/higher, so the card-rect detection
    below picks it up automatically wherever it lands."""
    width, height = RATIO_DIMS.get(ratio, (1080, 1080))

    # A tiny solid-green image becomes the card's media (object-fit: contain over
    # the card's own #161619 bg → the card area renders green where media sits).
    green_dir = work / f"plate_{slot}_media"
    if green_dir.exists():
        shutil.rmtree(green_dir)
    green_dir.mkdir(parents=True, exist_ok=True)
    green_png = green_dir / "01.png"
    run = subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", f"color=c={CHROMA_HEX}:s={width}x{height}",
         "-frames:v", "1", str(green_png)],
        capture_output=True, timeout=30,
    )
    if run.returncode != 0 or not green_png.exists():
        return None

    # Keep the brand as-is (incl. the channel logo) so the frozen plate carries
    # the top-left logo + footer mark that get composited over the video.
    plate_brand = dict(brand)
    cfg = {
        "slides_dir": str(green_dir.resolve()),
        "duration": 3,
        "ratio": ratio,
        "total_slides": total_slides,
        "brand": plate_brand,
        # fit:crop so the green stand-in COVERS the whole card (object-fit:cover),
        # leaving no dimmed blur-backdrop margins. Otherwise the card's left/right
        # edges render as dark pillars that survive the chroma key and sit on top
        # of the composited video. The real clip's own fit is applied separately.
        "slide": {
            "heading": title, "body": body, "fit": "crop",
            "category": category, "page_index": page_index,
        },
    }
    cfg_path = work / f"plate_{slot}_cfg.yaml"
    cfg_path.write_text(yaml.dump(cfg, default_flow_style=False), encoding="utf-8")

    plate_out = _run_make_carousel(cfg_path, work / f"plate_{slot}_out", kind_flag, ratio)
    if plate_out and plate_out.suffix == ".png":
        dest = work / f"plate_{slot}.png"
        shutil.move(str(plate_out), str(dest))
        return dest
    return None


def _render_cover_plate(*, title: str, hook: str, category: str,
                        brand: dict[str, Any], total_slides: int, ratio: str,
                        work: Path) -> Path | None:
    """Render the static COVER overlay as a single PNG with the media card
    filled chroma-green — the cover twin of _render_slide_plate. Returns the
    plate path. Used by the video-cover fast path: the browser render can't
    play a <video> during frame capture, so the real clip is composited into
    the detected card rect with ffmpeg instead."""
    width, height = RATIO_DIMS.get(ratio, (1080, 1080))
    green_dir = work / "cover_plate_media"
    if green_dir.exists():
        shutil.rmtree(green_dir)
    green_dir.mkdir(parents=True, exist_ok=True)
    green_png = green_dir / "01.png"
    run = subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", f"color=c={CHROMA_HEX}:s={width}x{height}",
         "-frames:v", "1", str(green_png)],
        capture_output=True, timeout=30,
    )
    if run.returncode != 0 or not green_png.exists():
        return None
    cfg = {
        "slides_dir": str(green_dir.resolve()),
        "duration": 3,
        "ratio": ratio,
        "total_slides": total_slides,
        "brand": dict(brand),
        # fit:crop → the green stand-in COVERS the card, so the detected rect is
        # the full media zone (same trick as the slide plate).
        "cover": {
            "headline": title.upper(),
            "body": hook,
            "category": category,
            "page_index": 1,
            "fit": "crop",
        },
    }
    cfg_path = work / "cover_plate_cfg.yaml"
    cfg_path.write_text(yaml.dump(cfg, default_flow_style=False), encoding="utf-8")
    plate_out = _run_make_carousel(cfg_path, work / "cover_plate_out", "--static", ratio)
    if plate_out and plate_out.suffix == ".png":
        dest = work / "cover_plate.png"
        shutil.move(str(plate_out), str(dest))
        return dest
    return None


def _detect_card_rect(plate: Path) -> tuple[int, int, int, int] | None:
    """Find the bounding box of the chroma-green media region in the plate PNG.
    Decodes the PNG to raw RGB via ffmpeg, then locates the green block with
    numpy (no Pillow dependency). Returns (x, y, w, h) or None."""
    try:
        import numpy as np

        # Probe exact dimensions.
        probe = subprocess.run(
            ["ffprobe", "-v", "quiet", "-select_streams", "v:0",
             "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(plate)],
            capture_output=True, text=True, timeout=15,
        )
        dims = probe.stdout.strip().split("x")
        if len(dims) != 2:
            return None
        w, h = int(dims[0]), int(dims[1])

        # Decode to raw RGB24 bytes.
        dec = subprocess.run(
            ["ffmpeg", "-v", "quiet", "-i", str(plate),
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            capture_output=True, timeout=30,
        )
        if dec.returncode != 0 or not dec.stdout:
            return None
        arr = np.frombuffer(dec.stdout, dtype=np.uint8)
        if arr.size != w * h * 3:
            return None
        arr = arr.reshape((h, w, 3))

        r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
        mask = (g > 180) & (r < 90) & (b < 90)   # near-pure green
        ys, xs = np.where(mask)
        if xs.size == 0:
            return None
        min_x, max_x = int(xs.min()), int(xs.max())
        min_y, max_y = int(ys.min()), int(ys.max())
        # ffmpeg overlay needs even offsets/dims for yuv420p; round inward.
        min_x &= ~1
        min_y &= ~1
        bw = (max_x - min_x + 1) & ~1
        bh = (max_y - min_y + 1) & ~1
        return (min_x, min_y, bw, bh)
    except Exception as e:  # noqa: BLE001
        log.warning("card rect detection failed: %s", e)
        return None


def _slide_filtergraph(*, mode: str, page_bg: str, card_bg: str,
                       cw: int, ch: int, cx: int, cy: int, w: int, h: int,
                       duration: int, chroma: str) -> str:
    """Build the ffmpeg filtergraph that drops input [0:v] into the card rect of
    plate [1:v] and keys the chroma out. `mode` picks how the clip fills the card:

      crop → scale to fill the card and crop the overflow (no bars).
      blur → sharp whole frame centered over a blurred, blown-up fill of itself.

    Neither mode produces flat letterbox bars. `card_bg` is accepted for a stable
    signature but unused now that no mode pads with a solid colour."""
    if mode == "crop":
        card = (
            f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h}[card];"
        )
    else:  # blur-fill
        card = (
            f"[0:v]split=2[vbg][vfg];"
            f"[vbg]scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},gblur=sigma=24[cardbg];"
            f"[vfg]scale={w}:{h}:force_original_aspect_ratio=decrease[cardfg];"
            f"[cardbg][cardfg]overlay=(W-w)/2:(H-h)/2[card];"
        )
    return (
        # solid page background canvas at the target ratio
        f"color=c={page_bg}:s={cw}x{ch}:d={duration}[bg];"
        f"{card}"
        # lay the card content onto the page bg at the card origin
        f"[bg][card]overlay={cx}:{cy}[withcard];"
        # key the green out of the plate. chromakey (YUV) gives a cleaner edge than
        # colorkey (RGB); we then despill by clamping the green channel to the max
        # of red/blue so no green fringe survives around the card's rounded border.
        f"[1:v]chromakey={chroma}:0.14:0.06,"
        f"format=rgba,"
        f"geq=r='r(X,Y)':b='b(X,Y)':a='alpha(X,Y)':"
        f"g='min(g(X,Y),max(r(X,Y),b(X,Y)))'[plate];"
        # plate over the video → frozen overlay on top, rounded corners mask edges
        f"[withcard][plate]overlay=0:0,format=yuv420p[outv]"
    )


def _composite_video_slide(*, video: Path, plate: Path, card: tuple[int, int, int, int],
                           duration: int, ratio: str, music: Path | None,
                           mode: str, out_path: Path) -> bool:
    """ffmpeg: drop `video` into the card rect of `plate`, key out the green,
    and write a branded slide MP4. Returns success.

    The plate already carries the rounded card border + drop shadow over a solid
    page background. The clip fills the card per `mode` (crop or blur-fill — never
    flat letterbox bars), then the green-keyed plate is laid on top so the frozen
    title/lockup sit above the video and the rounded corners mask the edges.
    """
    cw, ch = RATIO_DIMS.get(ratio, (1080, 1080))
    cx, cy, w, h = card

    filtergraph = _slide_filtergraph(
        mode=mode, page_bg=PAGE_BG, card_bg=CARD_BG,
        cw=cw, ch=ch, cx=cx, cy=cy, w=w, h=h,
        duration=duration, chroma=CHROMA_HEX,
    )

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-i", str(video),
           "-loop", "1", "-t", str(duration), "-i", str(plate)]
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(music)]
    cmd += ["-filter_complex", filtergraph, "-map", "[outv]"]
    if music:
        cmd += ["-map", "2:a", "-c:a", "aac", "-b:a", "160k"]
    else:
        cmd += ["-map", "0:a?", "-c:a", "aac", "-b:a", "160k"]
    cmd += ["-t", str(duration),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "20",
            "-r", "30", str(out_path)]

    result = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if result.returncode != 0:
        log.error("ffmpeg composite failed: %s", (result.stderr or "")[-400:])
        return False
    return out_path.exists() and out_path.stat().st_size > 0


def _render_one_slide(
    *,
    index: int,
    total: int,
    slide: dict[str, Any],
    ratio: str,
    output_dir: Path,
    work: Path,
    slide_brand: dict[str, Any],
    music: Path | None,
    slow_render: bool,
) -> dict[str, Any] | None:
    """Render a single inner slide (fast ffmpeg composite for video, else full
    make_carousel render). Returns a manifest entry or None on failure.
    Self-contained so it is safe to run concurrently across slides."""
    media: Path = slide["media"]
    slide_title: str = slide["title"]
    slide_body: list[str] = slide.get("body") or []
    slide_category: str = slide.get("category") or ""
    # A pinned, already-rendered slide image (e.g. user-replaced via the dashboard):
    # copy it through verbatim instead of regenerating from source media.
    pinned = slide.get("rendered")
    if pinned and Path(pinned).exists():
        suffix = Path(pinned).suffix or ".png"
        dest = output_dir / f"slide_{index}{suffix}"
        shutil.copy2(str(pinned), str(dest))
        _prune_stem_siblings(output_dir, f"slide_{index}", dest)
        log.info("[slide %d/%d] using pinned rendered image: %s", index, total, Path(pinned).name)
        return {"index": index, "media": str(dest), "title": slide_title, "pinned": True}

    duration = _slide_duration(media, slide.get("duration"))
    is_vid = _is_video(media)
    log.info("[slide %d/%d] %r (%ds) ← %s", index, total, slide_title, duration, media.name)

    # Resolve how this slide's media fills the card (crop vs blur-fill). Probe the
    # clip's pixel ratio; an explicit fit: overrides the auto decision.
    slide_fit: str = slide.get("fit") or "auto"
    target_w, target_h = RATIO_DIMS.get(ratio, (1080, 1080))
    clip_w, clip_h = _probe_dimensions(media) if is_vid else (None, None)
    fit_mode = decide_fit(
        clip_w, clip_h, target_w, target_h,
        override=None if slide_fit == "auto" else slide_fit,
    )

    dest: Path | None = None

    # FAST PATH (video only): render the frozen overlay once, ffmpeg-composite.
    if is_vid and not slow_render:
        plate = _render_slide_plate(
            title=slide_title, body=slide_body, brand=slide_brand, total_slides=total,
            ratio=ratio, work=work, slot=index,
            category=slide_category, page_index=index,
        )
        card = _detect_card_rect(plate) if plate else None
        if plate and card:
            out_path = output_dir / f"slide_{index}.mp4"
            ok = _composite_video_slide(
                video=media, plate=plate, card=card, duration=duration,
                ratio=ratio, music=music, mode=fit_mode, out_path=out_path,
            )
            if ok:
                dest = out_path
                log.info("[slide %d/%d] → %s (fast)", index, total, dest.name)
            else:
                log.warning("[slide %d/%d] fast path failed; falling back to browser", index, total)
        else:
            log.warning("[slide %d/%d] couldn't render/detect plate; browser fallback", index, total)

    # SLOW PATH (images, or fast-path fallback): full make_carousel render.
    if dest is None:
        slide_slides_dir = work / f"slide_{index}_slides"
        _stage_single_media(media, slide_slides_dir)
        slide_cfg: dict[str, Any] = {
            "slides_dir": str(slide_slides_dir.resolve()),
            "duration": duration,
            "ratio": ratio,
            "total_slides": total,
            "brand": slide_brand,
            "slide": {
                "heading": slide_title, "body": slide_body, "fit": fit_mode,
                "category": slide_category, "page_index": index,
            },
        }
        if music and is_vid:
            slide_cfg["music"] = str(music.resolve())
        slide_cfg_path = work / f"slide_{index}_cfg.yaml"
        slide_cfg_path.write_text(yaml.dump(slide_cfg, default_flow_style=False), encoding="utf-8")
        slide_out = _run_make_carousel(slide_cfg_path, work / f"slide_{index}_out", "--slide", ratio)
        if slide_out:
            dest = output_dir / f"slide_{index}{slide_out.suffix}"
            shutil.move(str(slide_out), str(dest))
            log.info("[slide %d/%d] → %s", index, total, dest.name)

    if dest is not None:
        # drop any other-extension leftover for this slide (image↔video swap)
        _prune_stem_siblings(output_dir, f"slide_{index}", dest)
        return {"index": index, "kind": "slide", "file": dest.name, "title": slide_title}
    log.error("[slide %d/%d] FAILED", index, total)
    return None


def _slide_concurrency() -> int:
    """How many slide renders to run at once. Browser renders are heavy (each
    spawns Chromium); cap to keep the machine responsive."""
    env = os.environ.get("GROUPED_CAROUSEL_WORKERS")
    if env and env.isdigit() and int(env) > 0:
        return int(env)
    cpu = os.cpu_count() or 4
    return max(1, min(3, cpu // 3))   # ~2-3 on an 8-core; each render is multi-core


# ---------------------------------------------------------------------------
# Incremental re-render cache
#
# Rendering a slide (esp. the browser path) is the expensive part of a
# re-render. Most re-renders change only one slide (an edited heading, a
# replaced clip) yet re-render all of them. We fingerprint every slide's render
# inputs into output_dir/.render_cache.json; on the next render a slide whose
# fingerprint is unchanged AND whose output file still exists is skipped.
# ---------------------------------------------------------------------------
RENDER_CACHE_NAME = ".render_cache.json"


def _media_stamp(path: Path | None) -> Any:
    """A cheap content stamp for a file: (size, mtime_ns). None if absent.
    Media files are large, so we avoid hashing bytes — size+mtime changes
    whenever the file is replaced or re-downloaded."""
    try:
        st = Path(path).stat()
        return [st.st_size, st.st_mtime_ns]
    except (OSError, TypeError):
        return None


def _fingerprint(payload: dict[str, Any]) -> str:
    """Stable SHA-256 over a render's inputs (order-independent via sort_keys)."""
    blob = json.dumps(payload, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _slide_fingerprint(*, index: int, total: int, slide: dict[str, Any],
                       ratio: str, brand: dict[str, Any], music: Path | None,
                       slow_render: bool) -> str:
    """Fingerprint everything that affects a single slide's rendered output."""
    media = slide.get("media")
    pinned = slide.get("rendered")
    return _fingerprint({
        "kind": "slide", "index": index, "total": total, "ratio": ratio,
        "title": slide.get("title"), "body": slide.get("body"),
        "category": slide.get("category"), "fit": slide.get("fit"),
        "duration": slide.get("duration"),
        "media": str(media), "media_stamp": _media_stamp(media),
        "pinned": str(pinned) if pinned else None,
        "pinned_stamp": _media_stamp(pinned) if pinned else None,
        "music": str(music) if music else None, "music_stamp": _media_stamp(music),
        "brand": brand, "slow_render": bool(slow_render),
    })


def _cover_fingerprint(*, title: str, hook: str, cover_category: str, ratio: str,
                       total: int, brand: dict[str, Any], first_media: Path,
                       cover_media: Path | None, cover_video: bool = False) -> str:
    """Fingerprint everything that affects the cover slide's rendered output."""
    return _fingerprint({
        "kind": "cover", "title": title, "hook": hook,
        "category": cover_category, "ratio": ratio, "total": total, "brand": brand,
        "first_media": str(first_media), "first_media_stamp": _media_stamp(first_media),
        "cover_media": str(cover_media) if cover_media else None,
        "cover_media_stamp": _media_stamp(cover_media) if cover_media else None,
        "cover_video": cover_video,
    })


def _load_render_cache(output_dir: Path) -> dict[str, str]:
    p = output_dir / RENDER_CACHE_NAME
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _stem_outputs(output_dir: Path, stem: str) -> list[Path]:
    """All rendered files for a slide/cover stem (e.g. 'cover', 'slide_3'),
    any extension. More than one means a stale leftover from a media-type
    change (image→video leaves slide_N.png beside slide_N.mp4)."""
    return [p for p in sorted(output_dir.glob(f"{stem}.*"))
            if p.is_file() and p.suffix.lower() != ".yaml"]


def _existing_output(output_dir: Path, stem: str) -> Path | None:
    """Return the already-rendered file for a slide/cover stem (e.g. 'cover',
    'slide_3') regardless of extension, or None if none exists."""
    outputs = _stem_outputs(output_dir, stem)
    return outputs[0] if outputs else None


def _prune_stem_siblings(output_dir: Path, stem: str, keep: Path) -> None:
    """Remove other-extension outputs for the same stem — e.g. the slide_4.png
    left behind when the slide's media became a video and the fresh output is
    slide_4.mp4. Exactly one file per stem may exist after a render."""
    for p in _stem_outputs(output_dir, stem):
        if p != keep:
            log.info("[cleanup] removing superseded %s (kept %s)", p.name, keep.name)
            p.unlink(missing_ok=True)


def build_carousel(
    *,
    title: str,
    hook: str,
    slides: list[dict[str, Any]],   # [{"media": Path, "title": str, "duration": int|None}]
    ratio: str,
    output_dir: Path,
    brand: dict[str, Any],
    music: Path | None,
    cover_category: str = "AI NEWS",  # gradient kicker on the cover slide
    cover_media: Path | None = None,  # explicit cover image; else derive from slides[0]
    cover_video: bool = False,      # video cover media → cover.mp4 (autoplaying
                                    # first slide) instead of a frozen still
    slow_render: bool = False,      # force full browser render (skip ffmpeg fast path)
    reuse_unchanged: bool = True,   # skip re-rendering slides whose inputs are unchanged
) -> dict[str, Any]:
    """Render the cover + every inner slide. Returns a manifest dict.

    Video slides use a fast ffmpeg composite by default (render the frozen
    title/branding plate once, then drop the video into the card). Pass
    slow_render=True to force the full frame-by-frame browser render instead.

    When reuse_unchanged is True (the default), a slide whose render inputs are
    identical to the previous run — and whose output file still exists — is left
    in place instead of re-rendered, so editing one slide only re-renders that
    slide. Pass reuse_unchanged=False to force a full rebuild.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    work = output_dir / "_work"
    work.mkdir(parents=True, exist_ok=True)

    prev_cache = _load_render_cache(output_dir) if reuse_unchanged else {}
    new_cache: dict[str, str] = {}
    reused_count = 0

    produced: list[dict[str, Any]] = []
    total = len(slides) + 1  # +1 for the cover

    # ---- Cover (slide 1) -------------------------------------------------
    log.info("[cover] %r over %d slides", title, total)
    # Use an explicit cover image if provided (e.g. user-replaced cover); else
    # derive the cover thumbnail from the first slide's media.
    first_media = cover_media if (cover_media and Path(cover_media).exists()) else slides[0]["media"]

    # BinaryFeed logo always sits top-left on the black canvas (not over media),
    # so use the channel logo directly rather than the brightness-based picker.
    channel_logo = _channel_logo()
    cover_brand = dict(brand)
    cover_brand["logo"] = channel_logo
    cover_brand["logo_mode"] = "dark" if channel_logo else "hidden"

    cover_fp = _cover_fingerprint(
        title=title, hook=hook, cover_category=cover_category, ratio=ratio,
        total=total, brand=cover_brand, first_media=first_media, cover_media=cover_media,
        cover_video=cover_video,
    )
    new_cache["cover"] = cover_fp
    existing_cover = _existing_output(output_dir, "cover")
    if reuse_unchanged and prev_cache.get("cover") == cover_fp and existing_cover:
        log.info("[cover] unchanged — reusing %s", existing_cover.name)
        produced.append({"index": 1, "kind": "cover", "file": existing_cover.name,
                         "title": title, "reused": True})
        reused_count += 1
    else:
        if cover_media and Path(cover_media).exists():
            log.info("[cover] using explicit cover_media: %s", Path(cover_media).name)
        cover_out = None
        if cover_video and _is_video(first_media):
            # ---- VIDEO COVER: ffmpeg fast path (same as video slides). The
            # headless browser render can't PLAY a <video> during frame capture
            # (media would render frozen), so instead: render the cover overlay
            # once as a chroma-green plate, then composite the actual moving
            # clip into the detected card rect. The cover shows the clip's
            # FIRST 10 seconds (shorter clips play out in full), keeping the
            # clip's own audio unless the batch has a music bed.
            clip_dur = _video_duration(first_media)
            duration = int(min(COVER_VIDEO_SECONDS, clip_dur)) or COVER_VIDEO_SECONDS
            log.info("[cover] video cover — compositing first %ds of clip",
                     duration)
            plate = _render_cover_plate(
                title=title, hook=hook, category=cover_category,
                brand=cover_brand, total_slides=total, ratio=ratio, work=work,
            )
            card = _detect_card_rect(plate) if plate else None
            if plate and card:
                clip_w, clip_h = _probe_dimensions(first_media)
                mode = decide_fit(clip_w, clip_h, card[2], card[3])
                out_mp4 = work / "cover_video_out.mp4"
                if _composite_video_slide(video=first_media, plate=plate,
                                          card=card, duration=duration,
                                          ratio=ratio, music=music,
                                          mode=mode, out_path=out_mp4):
                    cover_out = out_mp4
            if cover_out is None:
                log.warning("[cover] video composite failed — falling back to a still")

        if cover_out is None:
            cover_thumb = work / "cover_thumb.png"
            if _is_video(first_media):
                if not _extract_thumbnail(first_media, cover_thumb):
                    log.warning("couldn't extract cover thumbnail; using media directly")
                    cover_thumb = first_media
            else:
                cover_thumb = first_media

            cover_slides_dir = work / "cover_slides"
            _stage_single_media(cover_thumb, cover_slides_dir)

            cover_cfg = {
                "slides_dir": str(cover_slides_dir.resolve()),
                "duration": 5,
                "ratio": ratio,
                "total_slides": total,
                "brand": cover_brand,
                "cover": {
                    "headline": title.upper(),
                    "body": hook,
                    "category": cover_category,
                    "page_index": 1,
                },
            }
            cover_cfg_path = work / "cover_cfg.yaml"
            cover_cfg_path.write_text(yaml.dump(cover_cfg, default_flow_style=False), encoding="utf-8")
            cover_out = _run_make_carousel(cover_cfg_path, work / "cover_out", "--static", ratio)

        if cover_out:
            dest = output_dir / f"cover{cover_out.suffix}"
            # remove a stale cover of a different extension (e.g. cover.mp4 → cover.png)
            if existing_cover and existing_cover != dest:
                existing_cover.unlink(missing_ok=True)
            shutil.move(str(cover_out), str(dest))
            produced.append({"index": 1, "kind": "cover", "file": dest.name, "title": title})
            log.info("[cover] → %s", dest.name)
        else:
            log.error("[cover] FAILED")
            new_cache.pop("cover", None)   # don't cache a failed render

    # ---- Inner slides (2..N) — rendered concurrently --------------------
    slide_brand = dict(brand)
    # The BinaryFeed logo sits top-left in the header (and footer), on the black
    # canvas — clear of the media card — so every slide carries it.
    slide_brand["logo"] = channel_logo
    slide_brand["logo_mode"] = "dark" if channel_logo else "hidden"

    workers = _slide_concurrency()
    slide_results: list[dict[str, Any] | None] = [None] * len(slides)

    # Decide which slides can be reused (fingerprint unchanged + output present)
    # vs must be (re-)rendered. Reuse is resolved up front so only the changed
    # slides are dispatched to the (expensive) render pool.
    to_render: list[int] = []
    for pos, slide in enumerate(slides):
        index = pos + 2   # slide 1 is the cover
        fp = _slide_fingerprint(index=index, total=total, slide=slide, ratio=ratio,
                                brand=slide_brand, music=music, slow_render=slow_render)
        new_cache[f"slide_{index}"] = fp
        # If BOTH slide_N.mp4 and slide_N.png survive from an image↔video swap,
        # reuse the one matching the current media type and prune the other.
        outputs = _stem_outputs(output_dir, f"slide_{index}")
        want_video = _is_video(slide["media"])
        matching = [p for p in outputs
                    if (p.suffix.lower() == ".mp4") == want_video]
        existing = matching[0] if matching else (outputs[0] if outputs else None)
        if existing and len(outputs) > 1:
            _prune_stem_siblings(output_dir, f"slide_{index}", existing)
        if reuse_unchanged and prev_cache.get(f"slide_{index}") == fp and existing:
            log.info("[slide %d/%d] unchanged — reusing %s", index, total, existing.name)
            slide_results[pos] = {"index": index, "kind": "slide",
                                  "file": existing.name, "title": slide.get("title", ""),
                                  "reused": True}
            reused_count += 1
        else:
            to_render.append(pos)

    log.info("[slides] %d total · %d reused · rendering %d (up to %d at a time)",
             len(slides), len(slides) - len(to_render), len(to_render), workers)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {}
        for pos in to_render:
            index = pos + 2   # slide 1 is the cover
            fut = pool.submit(
                _render_one_slide,
                index=index, total=total, slide=slides[pos], ratio=ratio,
                output_dir=output_dir, work=work, slide_brand=slide_brand,
                music=music, slow_render=slow_render,
            )
            futures[fut] = pos
        for fut, pos in futures.items():
            try:
                slide_results[pos] = fut.result()
                if slide_results[pos] is None:
                    # a failed render must not keep a stale fingerprint cached
                    new_cache.pop(f"slide_{pos + 2}", None)
            except Exception as e:  # noqa: BLE001 — one slide failing never kills the batch
                log.error("[slide %d] crashed: %s", pos + 2, e)
                new_cache.pop(f"slide_{pos + 2}", None)

    produced.extend(r for r in slide_results if r is not None)

    # Drop stale slide outputs from a previous, longer run (e.g. a slide was
    # removed) so the gallery/UI doesn't show orphaned pages. Only true render
    # outputs (stem exactly slide_<N>) are candidates — anything else matching
    # the glob (slide_5_media.png, a user-staged source file) is SOURCE media
    # referenced by group_config.yaml and must never be collected.
    valid_stems = {f"slide_{i}" for i in range(2, total + 1)}
    for p in output_dir.glob("slide_*.*"):
        if (p.is_file() and re.fullmatch(r"slide_\d+", p.stem)
                and p.stem not in valid_stems):
            log.info("[cleanup] removing stale %s", p.name)
            p.unlink(missing_ok=True)

    # Persist the render cache for the next (incremental) run.
    try:
        (output_dir / RENDER_CACHE_NAME).write_text(
            json.dumps(new_cache, indent=2), encoding="utf-8")
    except OSError as e:
        log.warning("could not write render cache: %s", e)

    manifest = {
        "title": title,
        "ratio": ratio,
        "total_slides": total,
        "produced": produced,
        "count_produced": len(produced),
        "reused": reused_count,
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    if reused_count:
        log.info("[cache] reused %d/%d unchanged slides", reused_count, total)

    # Clean up the work dir (keep only the final slides + manifest).
    try:
        shutil.rmtree(work)
    except OSError:
        pass

    return manifest


def _localize_media(media: Path, batch_dir: Path) -> Path:
    """Copy `media` into <batch_dir>/media/ so the batch is self-contained —
    a batch must survive its source dirs (e.g. output/autopilot/<id>/) being
    deleted. Returns the local copy (collision-safe name); `media` untouched.
    Already-local files are returned as-is."""
    try:
        if media.is_relative_to(batch_dir):
            return media
    except (ValueError, OSError):
        pass
    media_dir = batch_dir / "media"
    media_dir.mkdir(parents=True, exist_ok=True)
    dest = media_dir / media.name
    n = 1
    while dest.exists() and not (dest.stat().st_size == media.stat().st_size
                                 and dest.stat().st_mtime_ns == media.stat().st_mtime_ns):
        dest = media_dir / f"{media.stem}_{n}{media.suffix}"
        n += 1
    if not dest.exists():
        shutil.copy2(media, dest)
    log.info("[localize] %s → %s", media, dest.relative_to(batch_dir))
    return dest


def _slides_from_manifest(cfg: dict[str, Any], base: Path,
                          *, allow_missing: bool = False,
                          localize_into: Path | None = None) -> list[dict[str, Any]]:
    """Parse the `slides:` list from a YAML manifest into resolved slide dicts.

    The manifest is the source of truth: a slide whose media is gone aborts the
    render (listing every missing path) rather than silently producing a shorter
    carousel. Pass allow_missing=True to skip broken slides with a warning.

    When `localize_into` (the batch/output dir) is given, media living outside
    it is copied into <dir>/media/ and the cfg entry is repointed at the copy —
    the caller is expected to persist the updated cfg back to disk.
    """
    raw_slides = cfg.get("slides") or []
    if not raw_slides:
        raise SystemExit("manifest 'slides:' is empty or missing")
    slides: list[dict[str, Any]] = []
    missing: list[str] = []
    for n, entry in enumerate(raw_slides, start=2):  # slide 1 is the cover
        if not isinstance(entry, dict) or not entry.get("media"):
            raise SystemExit(f"each slide needs a 'media:' path — got {entry!r}")
        media = Path(entry["media"])
        if not media.is_absolute():
            media = (base / media).resolve()
        if localize_into and media.exists():
            media = _localize_media(media, localize_into)
            entry["media"] = str(media)
        # optional pinned pre-rendered slide image (user-replaced via dashboard)
        rendered = entry.get("rendered")
        if rendered:
            rp = Path(rendered)
            if not rp.is_absolute():
                rp = (base / rp).resolve()
            rendered = str(rp)
        # A slide with a valid `rendered` pin can still render without its source.
        if not media.exists():
            if rendered and Path(rendered).exists():
                log.warning("media missing (%s) — using pinned rendered image", media.name)
            elif allow_missing:
                log.warning("media not found, skipping slide %d: %s", n, media)
                continue
            else:
                missing.append(f"  slide {n} ({entry.get('title', '?')!r}): {media}")
                continue
        slides.append({
            "media": media,
            "title": entry.get("title") or media.stem.replace("_", " "),
            "body": _normalize_body(entry.get("body")),
            "fit": _normalize_fit(entry.get("fit")),
            "category": (entry.get("category") or "").strip(),
            "duration": entry.get("duration"),
            "rendered": rendered,
        })
    if missing:
        raise SystemExit(
            "aborting: manifest references media that no longer exists —\n"
            + "\n".join(missing)
            + "\nFix the media: paths in group_config.yaml (or stage the files "
            "back), or pass --allow-missing to render without these slides."
        )
    if not slides:
        raise SystemExit("no slides with usable media remain (all sources missing)")
    return slides


def _normalize_fit(raw: Any) -> str:
    """Coerce a slide's `fit:` field to one of {"crop","blur","auto"}.

    Anything unrecognized (including None / non-string) → "auto" so the slide
    auto-decides. Case-insensitive and whitespace-tolerant."""
    if isinstance(raw, str):
        val = raw.strip().lower()
        if val in ("crop", "blur", "auto"):
            return val
    return "auto"


def _normalize_body(raw: Any) -> list[str]:
    """Coerce a slide's `body:` field into a list of sentence strings.

    Accepts a list of strings, a single string (split on blank lines), or None.
    The cover/heading is carried separately as the slide `title`; `body` holds the
    2-3 supporting sentences shown beneath it. Empty/missing → no body."""
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = raw.split("\n\n")
    elif isinstance(raw, (list, tuple)):
        parts = [str(p) for p in raw]
    else:
        parts = [str(raw)]
    return [p.strip() for p in parts if p and p.strip()]


def _slides_from_args(args: argparse.Namespace) -> list[dict[str, Any]]:
    """Parse --media / --slide-titles into resolved slide dicts."""
    media_paths = [Path(m).resolve() for m in args.media]
    for m in media_paths:
        if not m.exists():
            raise SystemExit(f"media not found: {m}")
    titles = args.slide_titles or []
    slides: list[dict[str, Any]] = []
    for i, media in enumerate(media_paths):
        title = titles[i] if i < len(titles) else media.stem.replace("_", " ")
        slides.append({"media": media, "title": title, "body": [], "fit": "auto",
                       "category": "", "duration": None})
    return slides


def main() -> int:
    ap = argparse.ArgumentParser(
        description="Build a themed multi-slide carousel (cover + per-media video slides)."
    )
    ap.add_argument("--config", type=Path, help="YAML manifest (title + slides[]).")
    ap.add_argument("--title", help="Carousel cover headline.")
    ap.add_argument("--hook", default="The stories everyone in AI is talking about.",
                    help="Cover sub-line under the headline.")
    ap.add_argument("--category", default=None,
                    help="Gradient cover category label (e.g. 'AI NEWS', 'AI SERIES').")
    ap.add_argument("--media", nargs="+", help="Media files, one per inner slide (in order).")
    ap.add_argument("--slide-titles", nargs="+",
                    help="Title line per slide (parallel to --media; defaults to filename).")
    ap.add_argument("--ratio", default="square",
                    help="square|portrait|vertical (default square).")
    ap.add_argument("--output", type=Path, default=None,
                    help="Output dir (default output/grouped-carousel/).")
    ap.add_argument("--music", type=Path, default=None,
                    help="Optional music bed looped under each video slide.")
    ap.add_argument("--slow-render", action="store_true",
                    help="Force full frame-by-frame browser render for every slide "
                         "(skip the fast ffmpeg composite). Slower but uses the "
                         "template's exact rendering path.")
    ap.add_argument("--force", "--no-reuse", dest="force", action="store_true",
                    help="Re-render every slide even if unchanged. By default a "
                         "re-render reuses slides whose inputs (text, media, ratio, "
                         "brand) are identical to the previous run, so editing one "
                         "slide only re-renders that slide.")
    ap.add_argument("--allow-missing", action="store_true",
                    help="Skip slides whose media: file is missing instead of "
                         "aborting. Without this flag the manifest is the source "
                         "of truth and missing media is a hard error.")
    ap.add_argument("--linkedin", action="store_true",
                    help="Also emit the LinkedIn variant under linkedin/: the "
                         "slides assembled into a PDF document post plus its "
                         "post copy (post.md).")
    ap.add_argument("--cover-video", action="store_true",
                    help="When the cover media is a video, render an autoplaying "
                         "cover.mp4 (frozen overlays, playing media) instead of "
                         "freezing a frame to cover.png. Also enabled by "
                         "`cover_video: true` in the YAML manifest.")
    args = ap.parse_args()

    # ---- assemble inputs from either a manifest or CLI args --------------
    if args.config:
        config_path = args.config.resolve()
        if not config_path.exists():
            log.error("config not found: %s", config_path)
            return 2
        cfg = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if not isinstance(cfg, dict):
            log.error("manifest must be a YAML mapping")
            return 2
        base = config_path.parent
        title = args.title or cfg.get("title")
        hook = cfg.get("hook", args.hook)
        cover_category = args.category or cfg.get("category") or "AI NEWS"
        ratio = args.ratio if args.ratio != "square" else cfg.get("ratio", "square")
        out_ref = cfg.get("output")
        output_dir = (args.output or (Path(out_ref) if out_ref else None)
                      or REPO_ROOT / "output" / "grouped-carousel")
        if not Path(output_dir).is_absolute():
            output_dir = (base / output_dir).resolve()
        else:
            output_dir = Path(output_dir).resolve()
        # Self-contained batches: copy any media living outside output_dir into
        # <output_dir>/media/ and repoint the manifest, so deleting a source dir
        # (e.g. output/autopilot/<id>/) can never break future re-renders.
        cfg_before = yaml.dump(cfg, default_flow_style=False, allow_unicode=True)
        cover_media_ref = cfg.get("cover_media")
        cover_media = None
        if cover_media_ref:
            cover_media = Path(cover_media_ref)
            if not cover_media.is_absolute():
                cover_media = (base / cover_media).resolve()
            if cover_media.exists():
                cover_media = _localize_media(cover_media, output_dir)
                cfg["cover_media"] = str(cover_media)
        slides = _slides_from_manifest(cfg, base, allow_missing=args.allow_missing,
                                       localize_into=output_dir)
        cfg_after = yaml.dump(cfg, default_flow_style=False, allow_unicode=True)
        if cfg_after != cfg_before:
            config_path.write_text(cfg_after, encoding="utf-8")
            log.info("[localize] repointed %s at batch-local media copies",
                     config_path.name)
        brand = {**DEFAULT_BRAND, **(cfg.get("brand") or {})}
        cover_video = bool(cfg.get("cover_video", False)) or args.cover_video
        music_ref = cfg.get("music")
        music = None
        if args.music:
            music = args.music.resolve()
        elif music_ref:
            music = Path(music_ref)
            if not music.is_absolute():
                music = (base / music).resolve()
    else:
        if not args.title or not args.media:
            log.error("provide either --config, or both --title and --media")
            return 2
        title = args.title
        hook = args.hook
        cover_category = args.category or "AI NEWS"
        ratio = args.ratio
        slides = _slides_from_args(args)
        brand = dict(DEFAULT_BRAND)
        music = args.music.resolve() if args.music else None
        cover_media = None
        cover_video = args.cover_video
        output_dir = (args.output or REPO_ROOT / "output" / "grouped-carousel").resolve()

    if music and not music.exists():
        log.warning("music not found: %s; proceeding without", music)
        music = None

    log.info("=" * 64)
    log.info("Grouped carousel: %r", title)
    log.info("  ratio=%s  slides=%d  output=%s", ratio, len(slides), output_dir)
    log.info("=" * 64)

    manifest = build_carousel(
        title=title, hook=hook, slides=slides, ratio=ratio,
        output_dir=output_dir, brand=brand, music=music,
        cover_category=cover_category, cover_media=cover_media,
        cover_video=cover_video,
        slow_render=args.slow_render, reuse_unchanged=not args.force,
    )

    # Generate an Instagram caption for the carousel (best-effort; never fatal).
    try:
        from pipeline.caption import write_caption_md
        cap_slides = [{"title": s.get("title", ""), "body": s.get("body")} for s in slides]
        cap_path = write_caption_md(output_dir, title, cap_slides)
        log.info("[caption] wrote %s", cap_path.name)
    except Exception as e:  # noqa: BLE001
        log.warning("[caption] generation failed: %s", e)

    # LinkedIn variant: PDF document post (slides as a swipeable flipbook) +
    # its post copy, under linkedin/ (best-effort; never fatal).
    if getattr(args, "linkedin", False):
        try:
            from pipeline.caption import write_caption_md as _wcm
            from pipeline.linkedin_pdf import build_linkedin_pdf
            li_post = _wcm(output_dir, title, cap_slides, platform="linkedin")
            log.info("[linkedin] wrote %s", li_post.relative_to(output_dir))
            build_linkedin_pdf(output_dir, title)
        except Exception as e:  # noqa: BLE001
            log.warning("[linkedin] generation failed: %s", e)

    ok = manifest["count_produced"]
    expected = manifest["total_slides"]
    log.info("=" * 64)
    log.info("DONE: %d/%d slides → %s", ok, expected, output_dir)
    log.info("=" * 64)
    return 0 if ok == expected else 1


if __name__ == "__main__":
    sys.exit(main())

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

Paths in a YAML manifest resolve relative to the manifest file.
The cover badge logo (dark/light) is auto-picked from assets/brands/binaryfeed/
based on the cover thumbnail's brightness, matching the autopilot pipeline.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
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
                        category: str = "", page_index: int = 0) -> Path | None:
    """Render the static slide overlay as a single PNG, with the media card
    filled chroma-green (a 1x1 green PNG scaled to fill). Returns the plate path."""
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

    plate_out = _run_make_carousel(cfg_path, work / f"plate_{slot}_out", "--slide", ratio)
    if plate_out and plate_out.suffix == ".png":
        dest = work / f"plate_{slot}.png"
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
    slow_render: bool = False,      # force full browser render (skip ffmpeg fast path)
) -> dict[str, Any]:
    """Render the cover + every inner slide. Returns a manifest dict.

    Video slides use a fast ffmpeg composite by default (render the frozen
    title/branding plate once, then drop the video into the card). Pass
    slow_render=True to force the full frame-by-frame browser render instead.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    work = output_dir / "_work"
    work.mkdir(parents=True, exist_ok=True)

    produced: list[dict[str, Any]] = []
    total = len(slides) + 1  # +1 for the cover

    # ---- Cover (slide 1) -------------------------------------------------
    log.info("[cover] %r over %d slides", title, total)
    # Use an explicit cover image if provided (e.g. user-replaced cover); else
    # derive the cover thumbnail from the first slide's media.
    first_media = cover_media if (cover_media and Path(cover_media).exists()) else slides[0]["media"]
    if cover_media and Path(cover_media).exists():
        log.info("[cover] using explicit cover_media: %s", Path(cover_media).name)
    cover_thumb = work / "cover_thumb.png"
    if _is_video(first_media):
        if not _extract_thumbnail(first_media, cover_thumb):
            log.warning("couldn't extract cover thumbnail; using media directly")
            cover_thumb = first_media
    else:
        cover_thumb = first_media

    cover_slides_dir = work / "cover_slides"
    _stage_single_media(cover_thumb, cover_slides_dir)

    # BinaryFeed logo always sits top-left on the black canvas (not over media),
    # so use the channel logo directly rather than the brightness-based picker.
    channel_logo = _channel_logo()
    cover_brand = dict(brand)
    cover_brand["logo"] = channel_logo
    cover_brand["logo_mode"] = "dark" if channel_logo else "hidden"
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
        shutil.move(str(cover_out), str(dest))
        produced.append({"index": 1, "kind": "cover", "file": dest.name, "title": title})
        log.info("[cover] → %s", dest.name)
    else:
        log.error("[cover] FAILED")

    # ---- Inner slides (2..N) — rendered concurrently --------------------
    slide_brand = dict(brand)
    # The BinaryFeed logo sits top-left in the header (and footer), on the black
    # canvas — clear of the media card — so every slide carries it.
    slide_brand["logo"] = channel_logo
    slide_brand["logo_mode"] = "dark" if channel_logo else "hidden"

    workers = _slide_concurrency()
    log.info("[slides] rendering %d slides, up to %d at a time", len(slides), workers)
    slide_results: list[dict[str, Any] | None] = [None] * len(slides)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {}
        for pos, slide in enumerate(slides):
            index = pos + 2   # slide 1 is the cover
            fut = pool.submit(
                _render_one_slide,
                index=index, total=total, slide=slide, ratio=ratio,
                output_dir=output_dir, work=work, slide_brand=slide_brand,
                music=music, slow_render=slow_render,
            )
            futures[fut] = pos
        for fut, pos in futures.items():
            try:
                slide_results[pos] = fut.result()
            except Exception as e:  # noqa: BLE001 — one slide failing never kills the batch
                log.error("[slide %d] crashed: %s", pos + 2, e)

    produced.extend(r for r in slide_results if r is not None)

    manifest = {
        "title": title,
        "ratio": ratio,
        "total_slides": total,
        "produced": produced,
        "count_produced": len(produced),
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Clean up the work dir (keep only the final slides + manifest).
    try:
        shutil.rmtree(work)
    except OSError:
        pass

    return manifest


def _slides_from_manifest(cfg: dict[str, Any], base: Path) -> list[dict[str, Any]]:
    """Parse the `slides:` list from a YAML manifest into resolved slide dicts."""
    raw_slides = cfg.get("slides") or []
    if not raw_slides:
        raise SystemExit("manifest 'slides:' is empty or missing")
    slides: list[dict[str, Any]] = []
    for entry in raw_slides:
        if not isinstance(entry, dict) or not entry.get("media"):
            raise SystemExit(f"each slide needs a 'media:' path — got {entry!r}")
        media = Path(entry["media"])
        if not media.is_absolute():
            media = (base / media).resolve()
        # optional pinned pre-rendered slide image (user-replaced via dashboard)
        rendered = entry.get("rendered")
        if rendered:
            rp = Path(rendered)
            if not rp.is_absolute():
                rp = (base / rp).resolve()
            rendered = str(rp)
        # Degrade gracefully when source media was deleted: a slide with a valid
        # `rendered` pin can still render; otherwise drop it (warn) instead of
        # aborting the whole carousel.
        if not media.exists():
            if rendered and Path(rendered).exists():
                log.warning("media missing (%s) — using pinned rendered image", media.name)
            else:
                log.warning("media not found, skipping slide: %s", media)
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
        cover_media_ref = cfg.get("cover_media")
        cover_media = None
        if cover_media_ref:
            cover_media = Path(cover_media_ref)
            if not cover_media.is_absolute():
                cover_media = (base / cover_media).resolve()
        ratio = args.ratio if args.ratio != "square" else cfg.get("ratio", "square")
        slides = _slides_from_manifest(cfg, base)
        brand = {**DEFAULT_BRAND, **(cfg.get("brand") or {})}
        music_ref = cfg.get("music")
        music = None
        if args.music:
            music = args.music.resolve()
        elif music_ref:
            music = Path(music_ref)
            if not music.is_absolute():
                music = (base / music).resolve()
        out_ref = cfg.get("output")
        output_dir = (args.output or (Path(out_ref) if out_ref else None)
                      or REPO_ROOT / "output" / "grouped-carousel")
        if not Path(output_dir).is_absolute():
            output_dir = (base / output_dir).resolve()
        else:
            output_dir = Path(output_dir).resolve()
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
        slow_render=args.slow_render,
    )

    # Generate an Instagram caption for the carousel (best-effort; never fatal).
    try:
        from pipeline.caption import write_caption_md
        cap_slides = [{"title": s.get("title", ""), "body": s.get("body")} for s in slides]
        cap_path = write_caption_md(output_dir, title, cap_slides)
        log.info("[caption] wrote %s", cap_path.name)
    except Exception as e:  # noqa: BLE001
        log.warning("[caption] generation failed: %s", e)

    ok = manifest["count_produced"]
    expected = manifest["total_slides"]
    log.info("=" * 64)
    log.info("DONE: %d/%d slides → %s", ok, expected, output_dir)
    log.info("=" * 64)
    return 0 if ok == expected else 1


if __name__ == "__main__":
    sys.exit(main())

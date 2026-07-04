#!/usr/bin/env python3
"""
make_reel.py — Export ONE BinaryFeed slide as an Instagram Reel (9:16 video).

A reel is a single vertical video, not a swipeable carousel. It reuses the exact
`carousel-slide` layout (framed media card on top; gradient category + big Inter
headline + support below) at the Instagram-reel aspect ratio (1080x1920), with
the bottom-right page-number pill HIDDEN (a reel is one page, not "N / total").

The copy is meant to be LIGHTER than a carousel slide — see
`scripts/pipeline/caption.generate_reel()` and the dashboard's "Export to reel"
panel, which pre-fills a reel-optimized heading/body the user can tweak before
rendering. This script itself just renders whatever text it's given.

Media routing (same fast/slow split as make_grouped_carousel):
  * VIDEO media → fast ffmpeg composite: render the frozen title/branding plate
    once, then drop the clip into the media card (crop or blur-fill). The clip's
    own audio is kept; a --music bed replaces it when given.
  * IMAGE media → render the still slide once through the browser template, then
    loop it into an N-second MP4 (a reel must be a video), muxing --music if any.

Usage
-----
    python scripts/make_reel.py \\
        --media output/batch/2026-.../slide_4_media.png \\
        --title "Atoms, moved one by one" \\
        --body  "Scientists can now place or remove single atoms with a microscope." \\
        --category RESEARCH \\
        --output output/batch/2026-.../reels/reel_4_atoms.mp4

Or from a YAML config (paths resolve relative to the config file):
    python scripts/make_reel.py --config reel.yaml

    # reel.yaml
    media: ./slide_4_media.png
    title: "Atoms, moved one by one"
    body: "Scientists can now place or remove single atoms with a microscope."
    category: RESEARCH
    ratio: vertical            # vertical|9:16|story|reel (default) — any RATIO works
    fit: auto                  # crop | blur | auto (default auto)
    duration: 8                # image reels: hold length; video reels: clip length
    music: ./bed.mp3           # optional
    output: ./reels/reel_4.mp4
    brand:
      name: BinaryFeed
"""

from __future__ import annotations

import argparse
import logging
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml  # type: ignore

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

# Reuse the grouped-carousel machinery verbatim — the reel is one slide rendered
# through the same `carousel-slide` template + fast video-composite path.
from make_grouped_carousel import (  # noqa: E402
    CHROMA_HEX,
    DEFAULT_BRAND,
    PAGE_BG,
    RATIO_DIMS,
    _channel_logo,
    _detect_card_rect,
    _is_video,
    _media_duration,
    _probe_dimensions,
    _render_slide_plate,
    _run_make_carousel,
    _stage_single_media,
    decide_fit,
)

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger("reel")

# Reels are 9:16 by design; keep the alias set open in case a caller wants a
# different vertical target (all map through make_grouped_carousel's RATIO_DIMS).
DEFAULT_RATIO = "vertical"

# Unlike a carousel slide (capped at 30s), a reel is a standalone video that can
# run the FULL length of its clip. Cap at Instagram's reel ceiling (15 min).
REEL_MAX_DURATION = 900


def _reel_duration(media: Path, requested: int | None) -> int:
    """Reel length in seconds. For video: the requested value, else the clip's
    OWN full length (so a >30s clip exports in full), capped at REEL_MAX_DURATION.
    For images: the requested value, else a short 6s hold."""
    if _is_video(media):
        base = requested if requested else (_media_duration(media) or 15)
    else:
        base = requested if requested else 6
    return max(2, min(REEL_MAX_DURATION, int(round(base))))


def _run_ffmpeg_with_progress(cmd: list[str], *, total_dur: float, label: str,
                              timeout: int) -> bool:
    """Run an ffmpeg command that has `-progress pipe:1 -nostats` appended,
    streaming a percentage to the log so the caller (and the dashboard, which
    tails our stdout) can show live progress. Returns success."""
    proc = subprocess.Popen(
        cmd + ["-progress", "pipe:1", "-nostats"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1,
    )
    last_pct = -5
    import time as _time
    start = _time.monotonic()
    try:
        assert proc.stdout
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("out_time_ms=") and total_dur > 0:
                try:
                    secs = int(line.split("=", 1)[1]) / 1_000_000
                except ValueError:
                    continue
                pct = max(0, min(100, int(secs / total_dur * 100)))
                if pct >= last_pct + 5:            # throttle to every ~5%
                    last_pct = pct
                    log.info("[%s] %d%%  (%.0f/%.0fs)", label, pct, secs, total_dur)
            if _time.monotonic() - start > timeout:
                proc.kill()
                log.error("[%s] timed out after %ds", label, timeout)
                return False
    finally:
        rc = proc.wait()
    if rc != 0:
        err = (proc.stderr.read() if proc.stderr else "") or ""
        log.error("[%s] ffmpeg failed: %s", label, err[-400:])
        return False
    log.info("[%s] 100%%", label)
    return True


def _prekey_plate(plate: Path, work: Path) -> Path:
    """Key the chroma-green out of the (still) plate ONCE, producing a transparent
    PNG. Doing this a single time — instead of a per-frame geq despill inside the
    composite — makes long reels render in a fraction of the time."""
    keyed = work / "plate_keyed.png"
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(plate),
        "-vf",
        f"chromakey={CHROMA_HEX}:0.14:0.06,format=rgba,"
        f"geq=r='r(X,Y)':b='b(X,Y)':a='alpha(X,Y)':"
        f"g='min(g(X,Y),max(r(X,Y),b(X,Y)))'",
        str(keyed),
    ]
    r = subprocess.run(cmd, capture_output=True, timeout=60)
    return keyed if (r.returncode == 0 and keyed.exists()) else plate


def _composite_reel(*, video: Path, plate: Path, card: tuple[int, int, int, int],
                    duration: int, ratio: str, music: Path | None, mode: str,
                    work: Path, out_path: Path) -> bool:
    """Drop `video` into the card rect of `plate` and lay the (pre-keyed) frozen
    overlay on top — a reel-tuned twin of make_grouped_carousel._composite_video_slide,
    but: (1) keys the still plate ONCE up front so the per-frame graph is a cheap
    overlay (scales to long clips), (2) streams progress, (3) uses a
    duration-scaled timeout. Returns success."""
    cw, ch = RATIO_DIMS.get(ratio, (1080, 1920))
    cx, cy, w, h = card
    keyed = _prekey_plate(plate, work)

    if mode == "crop":
        card_fg = (f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,"
                   f"crop={w}:{h}[card];")
    else:  # blur-fill
        card_fg = (
            f"[0:v]split=2[vbg][vfg];"
            f"[vbg]scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},gblur=sigma=24[cardbg];"
            f"[vfg]scale={w}:{h}:force_original_aspect_ratio=decrease[cardfg];"
            f"[cardbg][cardfg]overlay=(W-w)/2:(H-h)/2[card];"
        )
    filtergraph = (
        f"color=c={PAGE_BG}:s={cw}x{ch}:d={duration}[bg];"
        f"{card_fg}"
        f"[bg][card]overlay={cx}:{cy}[withcard];"
        f"[withcard][1:v]overlay=0:0,format=yuv420p[outv]"
    )

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-i", str(video),
           "-loop", "1", "-t", str(duration), "-i", str(keyed)]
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

    # scale the timeout with the clip length (encode is roughly real-time-ish):
    # 120s floor + 8x duration, so a 26s reel gets ~5.5min, a 5min reel ~40min.
    timeout = int(120 + duration * 8)
    ok = _run_ffmpeg_with_progress(cmd, total_dur=duration, label="composite",
                                   timeout=timeout)
    return ok and out_path.exists() and out_path.stat().st_size > 0


def _still_to_video(*, still: Path, duration: int, ratio: str,
                    music: Path | None, out_path: Path) -> bool:
    """Loop a still slide PNG into an N-second MP4 (a reel must be a video).
    Muxes `music` if given, else writes a silent track so the file always has
    audio (Instagram reels expect an audio stream)."""
    cw, ch = RATIO_DIMS.get(ratio, (1080, 1920))
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-loop", "1", "-t", str(duration), "-i", str(still)]
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(music)]
    else:
        cmd += ["-f", "lavfi", "-t", str(duration), "-i", "anullsrc=r=44100:cl=stereo"]
    cmd += [
        "-filter_complex",
        f"[0:v]scale={cw}:{ch}:force_original_aspect_ratio=increase,"
        f"crop={cw}:{ch},format=yuv420p[outv]",
        "-map", "[outv]", "-map", "1:a",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-r", "30",
        "-c:a", "aac", "-b:a", "160k", "-shortest", "-t", str(duration),
        str(out_path),
    ]
    ok = _run_ffmpeg_with_progress(cmd, total_dur=duration, label="composite",
                                   timeout=int(120 + duration * 8))
    return ok and out_path.exists() and out_path.stat().st_size > 0


def build_reel(
    *,
    media: Path,
    title: str,
    body: list[str] | str,
    category: str = "",
    ratio: str = DEFAULT_RATIO,
    output_path: Path,
    brand: dict[str, Any] | None = None,
    music: Path | None = None,
    fit: str = "auto",
    duration: int | None = None,
    slow_render: bool = False,
    caption: bool = True,
) -> bool:
    """Render ONE slide as a reel MP4 at `output_path`. Returns success.

    The page-number pill is hidden (total_slides=0, page_index=0), so the reel
    reads as a standalone video rather than page N of a carousel.

    When `caption` is True (the default), also generate an SEO-optimized
    Instagram caption for the reel and write it to `<output_path>.caption.md`
    (e.g. reel_2_foo.mp4 → reel_2_foo.caption.md), best-effort (never fatal).
    """
    if isinstance(body, str):
        body_list = [p.strip() for p in body.split("\n\n") if p.strip()]
    else:
        body_list = [str(p).strip() for p in (body or []) if str(p).strip()]

    output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    work = output_path.parent / f"_reel_work_{output_path.stem}"
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)

    # Brand always carries the BinaryFeed channel logo (top-left header + footer).
    reel_brand = {**DEFAULT_BRAND, **(brand or {})}
    channel_logo = _channel_logo()
    reel_brand["logo"] = channel_logo
    reel_brand["logo_mode"] = "dark" if channel_logo else "hidden"

    is_vid = _is_video(media)
    dur = _reel_duration(media, duration)
    target_w, target_h = RATIO_DIMS.get(ratio, (1080, 1920))
    clip_w, clip_h = _probe_dimensions(media) if is_vid else (None, None)
    fit_mode = decide_fit(clip_w, clip_h, target_w, target_h,
                          override=None if fit == "auto" else fit)

    log.info("=" * 60)
    log.info("Reel: %r (%ds, %s) ← %s", title, dur, ratio, media.name)
    log.info("=" * 60)

    ok = False
    try:
        # FAST PATH (video): frozen plate rendered once, ffmpeg-composite the clip.
        if is_vid and not slow_render:
            log.info("[reel] 1/2 rendering the frozen overlay…")
            plate = _render_slide_plate(
                title=title, body=body_list, brand=reel_brand,
                total_slides=0, ratio=ratio, work=work, slot=1,
                category=category, page_index=0,   # 0/0 → page pill hidden
                kind_flag="--reel",                # reel-safe 9:16 layout
            )
            card = _detect_card_rect(plate) if plate else None
            if plate and card:
                log.info("[reel] 2/2 compositing the %ds clip into the card…", dur)
                ok = _composite_reel(
                    video=media, plate=plate, card=card, duration=dur,
                    ratio=ratio, music=music, mode=fit_mode, work=work,
                    out_path=output_path,
                )
                if ok:
                    log.info("[reel] → %s (fast)", output_path.name)
                else:
                    log.warning("[reel] fast path failed; falling back to browser")
            else:
                log.warning("[reel] couldn't render/detect plate; browser fallback")

        # SLOW PATH (image, or fast-path fallback): render the still slide, then
        # loop it into an N-second video.
        if not ok:
            slide_slides_dir = work / "reel_slides"
            _stage_single_media(media, slide_slides_dir)
            cfg = {
                "slides_dir": str(slide_slides_dir.resolve()),
                "duration": dur,
                "ratio": ratio,
                "total_slides": 0,               # hide the "N / total" pill
                "brand": reel_brand,
                "slide": {
                    "heading": title, "body": body_list, "fit": fit_mode,
                    "category": category, "page_index": 0,
                },
            }
            if music and is_vid:
                cfg["music"] = str(music.resolve())
            cfg_path = work / "reel_cfg.yaml"
            cfg_path.write_text(yaml.dump(cfg, default_flow_style=False), encoding="utf-8")
            slide_out = _run_make_carousel(cfg_path, work / "reel_out", "--reel", ratio)
            if slide_out and slide_out.suffix.lower() == ".mp4":
                shutil.move(str(slide_out), str(output_path))
                ok = True
                log.info("[reel] → %s", output_path.name)
            elif slide_out:  # a still PNG → loop into a video
                ok = _still_to_video(still=slide_out, duration=dur, ratio=ratio,
                                     music=music, out_path=output_path)
                if ok:
                    log.info("[reel] → %s (still→video)", output_path.name)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    if not ok:
        log.error("[reel] FAILED")
        return ok

    # SEO caption (best-effort; never fails the render). Written alongside the
    # mp4 as <stem>.caption.md so the dashboard can show + copy it.
    if caption:
        try:
            from pipeline.caption import write_reel_caption_md
            body_text = " ".join(body_list)
            cap_path = output_path.with_suffix(".caption.md")
            log.info("[reel] generating SEO caption…")
            write_reel_caption_md(cap_path, title, body_text)
            log.info("[reel] caption → %s", cap_path.name)
        except Exception as e:  # noqa: BLE001
            log.warning("[reel] caption generation failed: %s", e)

    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description="Export one slide as an Instagram reel (9:16 video).")
    ap.add_argument("--config", type=Path, help="YAML config (media/title/body/…).")
    ap.add_argument("--media", type=Path, help="Slide media (image or video).")
    ap.add_argument("--title", help="Reel heading (the hero line).")
    ap.add_argument("--body", default="", help="Reel body (one short sentence).")
    ap.add_argument("--category", default="", help="Gradient kicker label (e.g. RESEARCH).")
    ap.add_argument("--ratio", default=DEFAULT_RATIO,
                    help="vertical|9:16|story|reel (default vertical). Any RATIO works.")
    ap.add_argument("--fit", default="auto", help="crop | blur | auto (default auto).")
    ap.add_argument("--duration", type=int, default=None,
                    help="Reel length in seconds (image: hold; video: clip length).")
    ap.add_argument("--music", type=Path, default=None, help="Optional music bed.")
    ap.add_argument("--output", type=Path, required=False, help="Output .mp4 path.")
    ap.add_argument("--slow-render", action="store_true",
                    help="Force full browser render (skip fast ffmpeg composite).")
    ap.add_argument("--no-caption", dest="caption", action="store_false",
                    help="Skip generating the SEO Instagram caption (<stem>.caption.md).")
    args = ap.parse_args()

    if args.config:
        config_path = args.config.resolve()
        if not config_path.exists():
            log.error("config not found: %s", config_path)
            return 2
        cfg = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        if not isinstance(cfg, dict):
            log.error("config must be a YAML mapping")
            return 2
        base = config_path.parent

        def _resolve(ref: str | None) -> Path | None:
            if not ref:
                return None
            p = Path(ref)
            return p if p.is_absolute() else (base / p).resolve()

        media = _resolve(args.media or cfg.get("media"))
        title = args.title or cfg.get("title") or (media.stem.replace("_", " ") if media else "")
        body = cfg.get("body", "") if not args.body else args.body
        category = args.category or cfg.get("category") or ""
        ratio = args.ratio if args.ratio != DEFAULT_RATIO else cfg.get("ratio", DEFAULT_RATIO)
        fit = args.fit if args.fit != "auto" else cfg.get("fit", "auto")
        duration = args.duration if args.duration is not None else cfg.get("duration")
        music = _resolve(str(args.music) if args.music else cfg.get("music"))
        brand = {**DEFAULT_BRAND, **(cfg.get("brand") or {})}
        out_ref = args.output or cfg.get("output")
        output_path = _resolve(str(out_ref)) if out_ref else (REPO_ROOT / "output" / "reels" / "reel.mp4")
    else:
        if not args.media or not args.output:
            log.error("provide either --config, or both --media and --output")
            return 2
        media = args.media.resolve()
        title = args.title or media.stem.replace("_", " ")
        body = args.body
        category = args.category
        ratio = args.ratio
        fit = args.fit
        duration = args.duration
        music = args.music.resolve() if args.music else None
        brand = dict(DEFAULT_BRAND)
        output_path = args.output.resolve()

    if not media or not media.exists():
        log.error("media not found: %s", media)
        return 2
    if music and not music.exists():
        log.warning("music not found: %s; proceeding without", music)
        music = None

    ok = build_reel(
        media=media, title=title, body=body, category=category, ratio=ratio,
        output_path=output_path, brand=brand, music=music, fit=fit,
        duration=duration, slow_render=args.slow_render, caption=args.caption,
    )
    if ok:
        size_mb = output_path.stat().st_size / (1024 * 1024)
        log.info("DONE → %s (%.2f MB)", output_path, size_mb)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())

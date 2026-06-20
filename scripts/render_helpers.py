#!/usr/bin/env python3
"""
render_helpers.py — Shared rendering utilities for ai-news-shorts.

Extracted from render_post.py so both the full pipeline (render_post.py) and
the standalone make_video.py CLI can reuse TTS, captions, audio mixing,
screenshot capture, and HyperFrames rendering without duplication.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any

# ============================================================================
# Constants
# ============================================================================

REPO_ROOT = Path(__file__).resolve().parent.parent
RENDERER_DIR = REPO_ROOT / "renderer"

# Shared dark wall texture used as the page background across every template.
# Templates reference it as a relative "bg-texture.jpg" beside their index.html
# and fall back to a flat colour in CSS if it is absent, so staging is best-effort.
BG_TEXTURE = REPO_ROOT / "assets" / "backgrounds" / "dark-texture.jpg"
BG_TEXTURE_FILENAME = "bg-texture.jpg"


def stage_background(work_dir: Path) -> bool:
    """Copy the shared background texture into a render work dir as
    bg-texture.jpg so templates can reference it relative to index.html.
    Best-effort: returns False (templates fall back to flat colour) if the
    asset is missing or the copy fails."""
    import shutil
    try:
        if BG_TEXTURE.exists():
            shutil.copyfile(BG_TEXTURE, work_dir / BG_TEXTURE_FILENAME)
            return True
    except OSError:
        pass
    return False

# Output spec
VIDEO_WIDTH = 1080
VIDEO_HEIGHT = 1920
VIDEO_FPS = 30
VIDEO_CODEC = "libx264"
AUDIO_CODEC = "aac"
AUDIO_BITRATE = "192k"
AUDIO_SAMPLE_RATE = 48000

# Playwright capture
PLAYWRIGHT_VIEWPORT = {"width": 1080, "height": 1350}
PLAYWRIGHT_NAV_TIMEOUT_MS = 30_000
PLAYWRIGHT_NETWORKIDLE_TIMEOUT_MS = 15_000
PLAYWRIGHT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 13_0) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

# Kokoro TTS
KOKORO_DEFAULT_VOICE = "af_alloy"
KOKORO_SAMPLE_RATE = 24000

# faster-whisper
WHISPER_MODEL_DEFAULT = "large-v3"
WHISPER_DEVICE_DEFAULT = "auto"
WHISPER_COMPUTE_DEFAULT = "int8"
WHISPER_BEAM_SIZE = 5

# Audio mix (Layer 5)
FFMPEG_LOUDNORM_TARGET_LUFS = -16.0
FFMPEG_LOUDNORM_MUSIC_LUFS = -22.0
FFMPEG_LOUDNORM_TRUE_PEAK = -1.0
FFMPEG_LOUDNORM_LRA = 11.0
FFMPEG_SIDECHAIN_THRESHOLD = 0.05
FFMPEG_SIDECHAIN_RATIO = 8
FFMPEG_SIDECHAIN_ATTACK_MS = 20
FFMPEG_SIDECHAIN_RELEASE_MS = 400
FFMPEG_MUSIC_PRE_VOLUME = 0.45
FFMPEG_MIX_WEIGHTS = "1.0 0.7"
FFMPEG_FADE_IN_SEC = 0.3
FFMPEG_FADE_OUT_SEC = 1.5

# VO duration
VO_DURATION_OVERRUN_TOLERANCE_SEC = 0.5
MIN_VO_DURATION_SEC = 5
MAX_VO_DURATION_SEC = 90

# Thumbnail
THUMBNAIL_FRAME_OFFSET_SEC = 0.5
THUMBNAIL_QUALITY = 2

log = logging.getLogger("render")


# ============================================================================
# Shell helpers
# ============================================================================

def utcnow_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def run_cmd(
    argv: list[str],
    *,
    cwd: Path | None = None,
    stage: str = "cmd",
    quiet: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run a subprocess, fail loud on non-zero exit."""
    pretty = " ".join(argv)
    log.debug("[%s] $ %s%s", stage, f"(cd {cwd}) " if cwd else "", pretty)
    proc = subprocess.run(
        argv,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        tail = (proc.stderr or "").strip().splitlines()[-25:]
        log.error("[%s] command failed (exit %d): %s", stage, proc.returncode, pretty)
        for line in tail:
            log.error("[%s] stderr| %s", stage, line)
        raise RuntimeError(f"{stage} failed: {argv[0]} exited {proc.returncode}")
    if not quiet and proc.stderr:
        tail = proc.stderr.strip().splitlines()[-3:]
        for line in tail:
            log.debug("[%s] %s", stage, line)
    return proc


def ffprobe_json(path: Path) -> dict[str, Any]:
    proc = run_cmd(
        [
            "ffprobe",
            "-v", "error",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        stage="ffprobe",
        quiet=True,
    )
    return json.loads(proc.stdout)


def media_duration_sec(path: Path) -> float:
    info = ffprobe_json(path)
    fmt = info.get("format", {})
    dur = fmt.get("duration")
    if dur is None:
        for stream in info.get("streams", []):
            if stream.get("duration"):
                return float(stream["duration"])
        raise RuntimeError(f"could not determine duration of {path}")
    return float(dur)


# ============================================================================
# Screenshot capture (Playwright)
# ============================================================================

def capture_screenshot(url: str, out_path: Path) -> Path:
    """Render `url` headless with Chromium and save a viewport PNG."""
    stage = "screenshot"
    log.info("[%s] capturing %s -> %s", stage, url, out_path.name)
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError as e:
        raise RuntimeError(
            "playwright not installed; run `pip install playwright && "
            "playwright install chromium`"
        ) from e

    out_path.parent.mkdir(parents=True, exist_ok=True)
    last_err: Exception | None = None
    for attempt in (1, 2):
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(
                    viewport=PLAYWRIGHT_VIEWPORT,
                    user_agent=PLAYWRIGHT_USER_AGENT,
                    device_scale_factor=2,
                )
                page = ctx.new_page()
                page.set_default_navigation_timeout(PLAYWRIGHT_NAV_TIMEOUT_MS)
                resp = page.goto(url, wait_until="domcontentloaded")
                if resp is None:
                    raise RuntimeError(f"no response from {url}")
                if resp.status >= 400:
                    raise RuntimeError(f"{url} returned HTTP {resp.status}")
                try:
                    page.wait_for_load_state(
                        "networkidle",
                        timeout=PLAYWRIGHT_NETWORKIDLE_TIMEOUT_MS,
                    )
                except Exception:
                    log.debug("[%s] networkidle timed out; continuing", stage)
                page.wait_for_timeout(500)
                page.screenshot(path=str(out_path), full_page=False)
                browser.close()
                size = out_path.stat().st_size
                log.info("[%s] OK %d bytes (attempt %d)", stage, size, attempt)
                return out_path
        except Exception as e:
            last_err = e
            log.warning("[%s] attempt %d failed: %s", stage, attempt, e)
            time.sleep(1.5)
    raise RuntimeError(f"screenshot capture failed for {url}: {last_err}")


# ============================================================================
# Voiceover (Kokoro TTS)
# ============================================================================

def generate_voiceover(
    text: str,
    out_mp3: Path,
    *,
    voice: str | None = None,
    target_duration_sec: int | None = None,
) -> Path:
    """Synthesize `text` with Kokoro -> out_mp3."""
    stage = "voiceover"
    voice = voice or os.environ.get("KOKORO_VOICE", KOKORO_DEFAULT_VOICE)
    log.info("[%s] kokoro voice=%s chars=%d", stage, voice, len(text))
    try:
        from kokoro import KPipeline  # type: ignore
        import soundfile as sf  # type: ignore
        import numpy as np  # type: ignore
    except ImportError as e:
        raise RuntimeError(
            "kokoro / soundfile / numpy not installed; "
            "run `pip install kokoro soundfile numpy`"
        ) from e

    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    wav_path = out_mp3.with_suffix(".wav")

    pipeline = KPipeline(lang_code="a")
    chunks: list[Any] = []
    for _, _, audio in pipeline(text, voice=voice):
        chunks.append(audio)
    if not chunks:
        raise RuntimeError("Kokoro produced no audio chunks")
    import numpy as np
    full = np.concatenate([np.asarray(c, dtype="float32") for c in chunks])
    sf.write(str(wav_path), full, KOKORO_SAMPLE_RATE)

    run_cmd(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(wav_path),
            "-c:a", "libmp3lame", "-q:a", "2", "-ar", str(KOKORO_SAMPLE_RATE),
            str(out_mp3),
        ],
        stage="voiceover.transcode",
    )

    measured = media_duration_sec(out_mp3)
    if target_duration_sec is not None:
        overrun = measured - target_duration_sec
        log.info(
            "[%s] OK measured=%.2fs target=%ds overrun=%+.2fs",
            stage, measured, target_duration_sec, overrun,
        )
        if overrun > VO_DURATION_OVERRUN_TOLERANCE_SEC:
            raise RuntimeError(
                f"voiceover {measured:.2f}s exceeds target "
                f"{target_duration_sec}s by {overrun:.2f}s "
                f"(tolerance {VO_DURATION_OVERRUN_TOLERANCE_SEC}s); "
                "shorten voiceover_script and re-draft"
            )
    else:
        log.info("[%s] OK measured=%.2fs (no target set)", stage, measured)

    try:
        wav_path.unlink()
    except OSError:
        pass
    return out_mp3


# ============================================================================
# Captions (faster-whisper)
# ============================================================================

def transcribe_captions(audio_path: Path, words_json: Path) -> list[dict[str, Any]]:
    """Run faster-whisper with word_timestamps and write a flat words.json."""
    stage = "captions"
    log.info("[%s] faster-whisper %s on %s", stage, WHISPER_MODEL_DEFAULT, audio_path.name)
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError as e:
        raise RuntimeError(
            "faster-whisper not installed; run `pip install faster-whisper`"
        ) from e

    device = os.environ.get("WHISPER_DEVICE", WHISPER_DEVICE_DEFAULT)
    compute = os.environ.get("WHISPER_COMPUTE", WHISPER_COMPUTE_DEFAULT)
    model = WhisperModel(WHISPER_MODEL_DEFAULT, device=device, compute_type=compute)
    segments, info = model.transcribe(
        str(audio_path),
        beam_size=WHISPER_BEAM_SIZE,
        word_timestamps=True,
        language="en",
        vad_filter=True,
    )
    words: list[dict[str, Any]] = []
    for seg in segments:
        if not seg.words:
            continue
        for w in seg.words:
            words.append({
                "word": w.word.strip(),
                "start_sec": round(float(w.start or 0.0), 3),
                "end_sec": round(float(w.end or 0.0), 3),
            })
    words_json.parent.mkdir(parents=True, exist_ok=True)
    words_json.write_text(json.dumps(words, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info(
        "[%s] OK words=%d duration=%.2fs language=%s",
        stage, len(words), info.duration, info.language,
    )
    if not words:
        raise RuntimeError("faster-whisper produced zero words")
    return words


def write_srt(words: list[dict[str, Any]], srt_path: Path, *, group_size: int = 6) -> Path:
    """Write a simple SRT sidecar grouping words into short cues."""
    def fmt(t: float) -> str:
        ms = int(round(t * 1000))
        h, ms = divmod(ms, 3_600_000)
        m, ms = divmod(ms, 60_000)
        s, ms = divmod(ms, 1000)
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    lines: list[str] = []
    cue = 1
    for i in range(0, len(words), group_size):
        chunk = words[i : i + group_size]
        if not chunk:
            continue
        text = " ".join(w["word"] for w in chunk).strip()
        lines.append(str(cue))
        lines.append(f"{fmt(chunk[0]['start_sec'])} --> {fmt(chunk[-1]['end_sec'])}")
        lines.append(text)
        lines.append("")
        cue += 1
    srt_path.write_text("\n".join(lines), encoding="utf-8")
    return srt_path


# ============================================================================
# Audio mixing (Layer 5)
# ============================================================================

def mix_audio(
    voiceover_mp3: Path,
    music_track: dict[str, Any] | None,
    out_audio: Path,
    *,
    duration_sec: int,
) -> Path:
    """Loudnorm voiceover + optional music with sidechain ducking."""
    stage = "mix"
    out_audio.parent.mkdir(parents=True, exist_ok=True)

    if music_track is None:
        log.info("[%s] no music; loudnorm-only on voiceover", stage)
        run_cmd(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(voiceover_mp3),
                "-af",
                f"loudnorm=I={FFMPEG_LOUDNORM_TARGET_LUFS}:"
                f"TP={FFMPEG_LOUDNORM_TRUE_PEAK}:LRA={FFMPEG_LOUDNORM_LRA}",
                "-ar", str(AUDIO_SAMPLE_RATE), "-ac", "2",
                "-c:a", "libmp3lame", "-q:a", "2",
                str(out_audio),
            ],
            stage="mix.vo-only",
        )
        return out_audio

    fade_out_start = max(0.0, duration_sec - FFMPEG_FADE_OUT_SEC)
    sc = (
        f"sidechaincompress=threshold={FFMPEG_SIDECHAIN_THRESHOLD}"
        f":ratio={FFMPEG_SIDECHAIN_RATIO}"
        f":attack={FFMPEG_SIDECHAIN_ATTACK_MS}"
        f":release={FFMPEG_SIDECHAIN_RELEASE_MS}"
        f":makeup=1"
    )
    filter_complex = (
        f"[1:a]aloop=loop=-1:size=2e9,"
        f"atrim=0:{duration_sec},"
        f"afade=t=in:st=0:d={FFMPEG_FADE_IN_SEC},"
        f"afade=t=out:st={fade_out_start}:d={FFMPEG_FADE_OUT_SEC},"
        f"loudnorm=I={FFMPEG_LOUDNORM_MUSIC_LUFS}:TP={FFMPEG_LOUDNORM_TRUE_PEAK}:LRA=11,"
        f"volume={FFMPEG_MUSIC_PRE_VOLUME}[music_pre];"
        f"[0:a]loudnorm=I={FFMPEG_LOUDNORM_TARGET_LUFS}:"
        f"TP={FFMPEG_LOUDNORM_TRUE_PEAK}:LRA={FFMPEG_LOUDNORM_LRA},"
        f"asplit=2[vo_main][vo_sc];"
        f"[music_pre][vo_sc]{sc}[music_ducked];"
        f"[vo_main][music_ducked]amix=inputs=2:duration=longest:"
        f"dropout_transition=0:weights='{FFMPEG_MIX_WEIGHTS}'[mixed]"
    )

    log.info(
        "[%s] mixing VO + %s (duration=%ds, ducking ratio=%d:1)",
        stage, music_track["relpath"], duration_sec, FFMPEG_SIDECHAIN_RATIO,
    )
    run_cmd(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(voiceover_mp3),
            "-i", str(music_track["path"]),
            "-filter_complex", filter_complex,
            "-map", "[mixed]",
            "-ar", str(AUDIO_SAMPLE_RATE), "-ac", "2",
            "-c:a", "libmp3lame", "-q:a", "2",
            str(out_audio),
        ],
        stage="mix.full",
    )
    return out_audio


# ============================================================================
# HyperFrames render
# ============================================================================

def render_video(work_dir: Path, out_silent: Path, *, renderer_dir: Path | None = None) -> Path:
    """Invoke `npx hyperframes render` pointed at work_dir with live output."""
    stage = "render"
    renderer_dir = renderer_dir or RENDERER_DIR
    out_silent.parent.mkdir(parents=True, exist_ok=True)
    log.info("[%s] hyperframes render -> %s", stage, out_silent)
    argv = [
        "npx", "hyperframes", "render",
        "--input", str(work_dir),
        "--output", str(out_silent),
        "--fps", str(VIDEO_FPS),
        "--quality", "standard",
        "--gpu",
    ]
    log.debug("[%s] $ %s", stage, " ".join(argv))
    proc = subprocess.run(
        argv,
        cwd=str(renderer_dir),
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"hyperframes render failed (exit {proc.returncode})")
    if not out_silent.exists():
        raise RuntimeError(f"hyperframes did not produce {out_silent}")
    return out_silent


# ============================================================================
# Mux audio + video
# ============================================================================

def mux_final(
    silent_video: Path,
    audio: Path,
    final_mp4: Path,
    *,
    expect_width: int = VIDEO_WIDTH,
    expect_height: int = VIDEO_HEIGHT,
) -> Path:
    """Combine silent video + mixed audio -> H.264/AAC final.mp4.

    Verifies output dimensions against (expect_width, expect_height); defaults to
    the standard 1080x1920 vertical, but square/other ratios can override.
    """
    stage = "mux"
    log.info("[%s] muxing %s + %s -> %s", stage, silent_video.name, audio.name, final_mp4.name)
    final_mp4.parent.mkdir(parents=True, exist_ok=True)
    run_cmd(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(silent_video),
            "-i", str(audio),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", VIDEO_CODEC, "-pix_fmt", "yuv420p", "-preset", "medium", "-crf", "20",
            "-c:a", AUDIO_CODEC, "-b:a", AUDIO_BITRATE, "-ar", str(AUDIO_SAMPLE_RATE),
            "-r", str(VIDEO_FPS),
            "-shortest",
            "-movflags", "+faststart",
            str(final_mp4),
        ],
        stage="mux.ffmpeg",
    )

    info = ffprobe_json(final_mp4)
    vstream = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    if vstream is None:
        raise RuntimeError("final.mp4 has no video stream")
    w, h = int(vstream["width"]), int(vstream["height"])
    fps_str = vstream.get("r_frame_rate", "0/1")
    try:
        num, den = (int(x) for x in fps_str.split("/"))
        fps = num / den if den else 0
    except Exception:
        fps = 0
    if (w, h) != (expect_width, expect_height):
        raise RuntimeError(f"final.mp4 is {w}x{h}, expected {expect_width}x{expect_height}")
    if abs(fps - VIDEO_FPS) > 0.5:
        raise RuntimeError(f"final.mp4 fps={fps:.2f}, expected {VIDEO_FPS}")
    log.info("[%s] OK %dx%d @ %.1ffps duration=%.2fs",
             stage, w, h, fps, float(info["format"]["duration"]))
    return final_mp4


# ============================================================================
# Thumbnail
# ============================================================================

def extract_thumbnail(final_mp4: Path, thumb_jpg: Path) -> Path:
    stage = "thumbnail"
    log.info("[%s] frame @ %.1fs -> %s", stage, THUMBNAIL_FRAME_OFFSET_SEC, thumb_jpg.name)
    run_cmd(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", str(THUMBNAIL_FRAME_OFFSET_SEC),
            "-i", str(final_mp4),
            "-frames:v", "1",
            "-q:v", str(THUMBNAIL_QUALITY),
            str(thumb_jpg),
        ],
        stage="thumbnail.ffmpeg",
    )
    return thumb_jpg

#!/usr/bin/env python3
"""
render_post.py — Layer 4 + 5 orchestrator for ai-news-shorts.

Reads a Layer 3 post directory (script.json + source_meta.json) and produces a
ready-to-upload 1080x1920 H.264/AAC short under queue/<date>/<slug>/, plus a
caption.md, thumbnail.jpg, and metadata.json audit log.

Pipeline (fail-loud at each stage):
    1. Load + validate inputs
    2. Capture source screenshot (Playwright / Chromium)
    3. Generate voiceover (Kokoro 82M, local)
    4. Transcribe word-level captions (faster-whisper large-v3)
    5. Pick music bed (mood -> assets/music/<mood>/, recent-use blocklist)
    6. Mix audio (ffmpeg loudnorm + sidechain ducking)
    7. Stage Hyperframes input directory
    8. Render via `npx hyperframes render`
    9. Mux silent video + mixed audio (ffmpeg)
   10. Extract thumbnail (ffmpeg)
   11. Write caption.md
   12. Write metadata.json
   13. Cleanup intermediates (unless --keep-intermediates)
   14. Print summary

Usage:
    scripts/render_post.py --post-dir posts/2026-06-06/claude-does-nmr
    scripts/render_post.py --post-dir <path> --queue-dir queue/foo --verbose
    scripts/render_post.py --post-dir <path> --skip-render          # all assets, no MP4
    scripts/render_post.py --post-dir <path> --keep-intermediates    # debug

Environment:
    KOKORO_VOICE        Override TTS voice (default: af_alloy)
    WHISPER_DEVICE      Override faster-whisper device (default: auto)
    WHISPER_COMPUTE     Override faster-whisper compute_type (default: int8)

External dependencies (must be on PATH or importable):
    - ffmpeg, ffprobe (Homebrew: `brew install ffmpeg`)
    - npx + Node 22+ (Homebrew: `brew install node`)
    - hyperframes installed in <repo>/renderer/ via `npm install`
    - Python: kokoro, soundfile, faster-whisper, playwright (>= 1.60)
    - `playwright install chromium` once after pip install

Reference: docs/layers/04-asset-assembly.md, docs/layers/05-music-audio.md,
.workflow-scratch/layer-4-build/01-inputs-digest.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# ============================================================================
# Constants & paths
# ============================================================================

REPO_ROOT = Path(__file__).resolve().parent.parent
RENDERER_DIR = REPO_ROOT / "renderer"
TEMPLATES_DIR = RENDERER_DIR / "templates"
DEFAULT_TEMPLATE = TEMPLATES_DIR / "news-reel" / "index.html"
BRANDING_JSON = RENDERER_DIR / "branding.json"
MUSIC_LIBRARY_DIR = REPO_ROOT / "assets" / "music"
MUSIC_LICENSE_JSON = MUSIC_LIBRARY_DIR / "license.json"
RECENT_MUSIC_CACHE = REPO_ROOT / ".cache" / "recent_music.json"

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
FFMPEG_LOUDNORM_TARGET_LUFS = -16.0   # voiceover target
FFMPEG_LOUDNORM_MUSIC_LUFS = -22.0    # music bed target (under voice)
FFMPEG_LOUDNORM_TRUE_PEAK = -1.0      # dBTP
FFMPEG_LOUDNORM_LRA = 11.0            # loudness range
FFMPEG_SIDECHAIN_THRESHOLD = 0.05     # ducking threshold
FFMPEG_SIDECHAIN_RATIO = 8
FFMPEG_SIDECHAIN_ATTACK_MS = 20
FFMPEG_SIDECHAIN_RELEASE_MS = 400
FFMPEG_MUSIC_PRE_VOLUME = 0.45        # pre-attenuation before sidechain
FFMPEG_MIX_WEIGHTS = "1.0 0.7"        # [voice music]
FFMPEG_FADE_IN_SEC = 0.3
FFMPEG_FADE_OUT_SEC = 1.5
VO_DURATION_OVERRUN_TOLERANCE_SEC = 0.5

# VO/render duration sanity bounds
MIN_VO_DURATION_SEC = 5
MAX_VO_DURATION_SEC = 90

# Thumbnail
THUMBNAIL_FRAME_OFFSET_SEC = 0.5
THUMBNAIL_QUALITY = 2  # ffmpeg -q:v scale 2..31, lower is better

# Recent-music blocklist
RECENT_MUSIC_BLOCKLIST_LEN = 7

# Music moods (legal values per script.schema.json)
LEGAL_MOODS = ("chill", "hype", "serious", "neutral")
MOOD_FALLBACK = "neutral"

# Stages we keep visible to operator after cleanup
KEEP_AFTER_CLEANUP = {
    "final.mp4",
    "caption.md",
    "thumbnail.jpg",
    "metadata.json",
    "captions.srt",
}


# ============================================================================
# Logging
# ============================================================================

logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger("render")


# ============================================================================
# Helpers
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
    """Run a subprocess, fail loud on non-zero exit, log invocation + tail of stderr."""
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
        # ffmpeg uses stderr for progress; just log the last few lines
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
        # try video stream
        for stream in info.get("streams", []):
            if stream.get("duration"):
                return float(stream["duration"])
        raise RuntimeError(f"could not determine duration of {path}")
    return float(dur)


def slug_from_post_dir(post_dir: Path) -> tuple[str, str]:
    """Return (date, slug). post_dir expected to look like .../posts/<date>/<slug>/."""
    parts = post_dir.resolve().parts
    if len(parts) < 3:
        raise RuntimeError(f"post-dir does not look like .../<date>/<slug>: {post_dir}")
    date_str, slug = parts[-2], parts[-1]
    # light sanity check on the date — must look like YYYY-MM-DD
    if not (len(date_str) == 10 and date_str[4] == "-" and date_str[7] == "-"):
        log.warning("post-dir parent %r does not look like a YYYY-MM-DD date", date_str)
    return date_str, slug


# ============================================================================
# 1. Load + validate inputs
# ============================================================================

REQUIRED_SCRIPT_FIELDS = (
    "draft_id",
    "item_id",
    "source_url",
    "source_handle",
    "headline",
    "voiceover_script",
    "voiceover_duration_sec",
    "hook",
    "cta",
    "on_screen_text",
    "caption_ig",
    "caption_yt",
    "music_mood",
    "screenshot_subject",
    "quality_gate_status",
)


def load_inputs(
    post_dir: Path,
    *,
    force_manual_review: bool,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Read script.json, source_meta.json, branding.json. Validate + return."""
    stage = "inputs"
    log.info("[%s] loading from %s", stage, post_dir)

    script_path = post_dir / "script.json"
    source_meta_path = post_dir / "source_meta.json"
    if not script_path.exists():
        raise RuntimeError(f"script.json not found at {script_path}")
    if not source_meta_path.exists():
        log.warning("[%s] source_meta.json missing; proceeding with empty stub", stage)
        source_meta = {}
    else:
        source_meta = json.loads(source_meta_path.read_text(encoding="utf-8"))

    script = json.loads(script_path.read_text(encoding="utf-8"))
    missing = [k for k in REQUIRED_SCRIPT_FIELDS if k not in script]
    if missing:
        raise RuntimeError(f"script.json missing required fields: {missing}")

    if script["music_mood"] not in LEGAL_MOODS:
        raise RuntimeError(
            f"music_mood={script['music_mood']!r} not in {LEGAL_MOODS}"
        )

    vo_dur = int(script["voiceover_duration_sec"])
    if not (MIN_VO_DURATION_SEC <= vo_dur <= MAX_VO_DURATION_SEC):
        raise RuntimeError(
            f"voiceover_duration_sec={vo_dur} outside "
            f"[{MIN_VO_DURATION_SEC}, {MAX_VO_DURATION_SEC}]"
        )

    if script["quality_gate_status"] != "passed" and not force_manual_review:
        raise RuntimeError(
            f"quality_gate_status={script['quality_gate_status']!r}; refuse render. "
            "Pass --force-manual-review to override."
        )

    branding = (
        json.loads(BRANDING_JSON.read_text(encoding="utf-8"))
        if BRANDING_JSON.exists()
        else {}
    )

    log.info(
        "[%s] OK draft=%s slug-headline=%r vo=%ss mood=%s",
        stage,
        script["draft_id"],
        script["headline"][:48],
        vo_dur,
        script["music_mood"],
    )
    return script, source_meta, branding


# ============================================================================
# 2. Capture source screenshot (Playwright)
# ============================================================================

def capture_screenshot(url: str, out_path: Path) -> Path:
    """Render `url` headless with Chromium and save a viewport PNG to out_path."""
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
                    device_scale_factor=2,  # crisp screenshots
                )
                page = ctx.new_page()
                page.set_default_navigation_timeout(PLAYWRIGHT_NAV_TIMEOUT_MS)
                resp = page.goto(url, wait_until="domcontentloaded")
                if resp is None:
                    raise RuntimeError(f"no response from {url}")
                if resp.status >= 400:
                    raise RuntimeError(f"{url} returned HTTP {resp.status}")
                # best-effort wait for network idle, but don't hard-fail on it
                try:
                    page.wait_for_load_state(
                        "networkidle",
                        timeout=PLAYWRIGHT_NETWORKIDLE_TIMEOUT_MS,
                    )
                except Exception:
                    log.debug("[%s] networkidle timed out; continuing", stage)
                # small pause for late-binding JS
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
# 3. Generate voiceover (Kokoro)
# ============================================================================

def generate_voiceover(
    text: str,
    out_mp3: Path,
    *,
    voice: str,
    target_duration_sec: int,
) -> Path:
    """Synthesize `text` with Kokoro -> out_mp3 (transcoded from WAV via ffmpeg)."""
    stage = "voiceover"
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

    pipeline = KPipeline(lang_code="a")  # 'a' = American English
    chunks: list[Any] = []
    for _, _, audio in pipeline(text, voice=voice):
        chunks.append(audio)
    if not chunks:
        raise RuntimeError("Kokoro produced no audio chunks")
    full = np.concatenate([np.asarray(c, dtype="float32") for c in chunks])
    sf.write(str(wav_path), full, KOKORO_SAMPLE_RATE)

    # Transcode WAV -> MP3 for downstream uniformity (and smaller intermediates)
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
    # remove the WAV intermediate; we always operate on mp3 from here
    try:
        wav_path.unlink()
    except OSError:
        pass
    return out_mp3


# ============================================================================
# 4. Transcribe word-level captions (faster-whisper)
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
# 5. Pick music
# ============================================================================

def _load_recent_music() -> list[str]:
    if not RECENT_MUSIC_CACHE.exists():
        return []
    try:
        return list(json.loads(RECENT_MUSIC_CACHE.read_text(encoding="utf-8")))
    except Exception:
        return []


def _save_recent_music(recent: list[str]) -> None:
    RECENT_MUSIC_CACHE.parent.mkdir(parents=True, exist_ok=True)
    RECENT_MUSIC_CACHE.write_text(
        json.dumps(recent[-RECENT_MUSIC_BLOCKLIST_LEN:], indent=2),
        encoding="utf-8",
    )


def _load_music_license() -> dict[str, dict[str, Any]]:
    if not MUSIC_LICENSE_JSON.exists():
        return {}
    raw = json.loads(MUSIC_LICENSE_JSON.read_text(encoding="utf-8"))
    out: dict[str, dict[str, Any]] = {}
    for entry in raw.get("tracks", []):
        out[entry["file"]] = entry
    return out


def pick_music(mood: str) -> dict[str, Any] | None:
    """Pick a track from assets/music/<mood>/ honoring the recent-use blocklist.

    Returns dict with keys: path, relpath, title, artist, license, license_url
    Returns None if nothing usable is available (caller falls back to VO-only).
    """
    stage = "music"
    license_index = _load_music_license()
    recent = _load_recent_music()

    def _candidates(m: str) -> list[Path]:
        d = MUSIC_LIBRARY_DIR / m
        if not d.is_dir():
            return []
        return sorted(p for p in d.iterdir() if p.suffix.lower() in (".mp3", ".wav", ".m4a"))

    chosen_mood = mood
    pool = _candidates(chosen_mood)
    if not pool and chosen_mood != MOOD_FALLBACK:
        log.warning("[%s] no tracks for mood=%s; falling back to %s", stage, mood, MOOD_FALLBACK)
        chosen_mood = MOOD_FALLBACK
        pool = _candidates(chosen_mood)
    if not pool:
        log.warning("[%s] no tracks available (mood=%s); proceeding without music", stage, mood)
        return None

    # block recent
    relpaths = [str(p.relative_to(MUSIC_LIBRARY_DIR)) for p in pool]
    fresh = [p for p, rel in zip(pool, relpaths) if rel not in recent]
    if not fresh:
        log.info("[%s] all %d tracks in recent blocklist; reusing pool", stage, len(pool))
        fresh = pool

    track = random.choice(fresh)
    relpath = str(track.relative_to(MUSIC_LIBRARY_DIR))
    license_entry = license_index.get(relpath, {})

    if not license_entry:
        log.warning(
            "[%s] track %s has NO entry in license.json — proceeding "
            "but audit trail will be incomplete",
            stage, relpath,
        )

    recent.append(relpath)
    _save_recent_music(recent)
    log.info("[%s] OK %s (mood=%s)", stage, relpath, chosen_mood)
    return {
        "path": track,
        "relpath": relpath,
        "title": license_entry.get("title"),
        "artist": license_entry.get("artist"),
        "license": license_entry.get("license"),
        "license_url": license_entry.get("license_url"),
        "attribution_text": license_entry.get("attribution_text"),
        "mood": chosen_mood,
    }


# ============================================================================
# 6. Mix audio (Layer 5)
# ============================================================================

def mix_audio(
    voiceover_mp3: Path,
    music_track: dict[str, Any] | None,
    out_audio: Path,
    *,
    duration_sec: int,
) -> Path:
    """Loudnorm voiceover + optional music with sidechain ducking -> out_audio (mp3)."""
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
# 7. Stage Hyperframes input dir
# ============================================================================

def stage_hyperframes_dir(
    *,
    template_html: Path,
    work_dir: Path,
    script: dict[str, Any],
    source_meta: dict[str, Any],
    branding: dict[str, Any],
    words: list[dict[str, Any]],
    screenshot_path: Path,
    audio_path: Path,
) -> Path:
    """Copy template + assets into work_dir and inject a #post-data <script> tag."""
    stage = "stage"
    log.info("[%s] preparing %s", stage, work_dir)
    if not template_html.exists():
        raise RuntimeError(
            f"hyperframes template not found at {template_html}; "
            "create it first (Layer 4 phase 3)"
        )

    work_dir.mkdir(parents=True, exist_ok=True)
    target_index = work_dir / "index.html"
    target_index.write_text(template_html.read_text(encoding="utf-8"), encoding="utf-8")

    # copy assets next to the index
    target_screenshot = work_dir / "source_screenshot.png"
    target_audio = work_dir / "audio.mp3"
    shutil.copyfile(screenshot_path, target_screenshot)
    shutil.copyfile(audio_path, target_audio)

    # inject post-data block at the start of <body>
    payload = {
        "script": script,
        "source_meta": source_meta,
        "branding": branding,
        "words": words,
        "assets": {
            "screenshot": "source_screenshot.png",
            "audio": "audio.mp3",
        },
        "render": {
            "width": VIDEO_WIDTH,
            "height": VIDEO_HEIGHT,
            "fps": VIDEO_FPS,
            "duration_sec": int(script["voiceover_duration_sec"]),
        },
    }
    payload_json = json.dumps(payload, ensure_ascii=False)
    inject = (
        '<script type="application/json" id="post-data">'
        f"{payload_json}"
        "</script>\n"
    )
    html = target_index.read_text(encoding="utf-8")
    if "<body" in html:
        # insert immediately after the opening <body ...> tag
        head, sep, tail = html.partition(">")
        # head is "<body ..." up to but excluding ">". If <body has attrs, that's fine.
        # We need the partition to be at the FIRST "<body", so do this more carefully:
        idx = html.find("<body")
        end = html.find(">", idx)
        if idx == -1 or end == -1:
            raise RuntimeError("template index.html lacks a parseable <body> tag")
        html = html[: end + 1] + "\n" + inject + html[end + 1 :]
    else:
        # no body — append at top (atypical, but tolerate)
        html = inject + html
    target_index.write_text(html, encoding="utf-8")

    log.info(
        "[%s] OK index=%s screenshot=%s audio=%s payload_bytes=%d",
        stage, target_index.name, target_screenshot.name, target_audio.name,
        len(payload_json),
    )
    return target_index


# ============================================================================
# 8. Render with Hyperframes
# ============================================================================

def render_video(work_dir: Path, out_silent: Path) -> Path:
    """Invoke `npx hyperframes render` from RENDERER_DIR pointed at work_dir."""
    stage = "render"
    out_silent.parent.mkdir(parents=True, exist_ok=True)
    log.info("[%s] hyperframes render -> %s", stage, out_silent)
    # `npx hyperframes render` looks at the project root for index.html; we point
    # it at our work_dir via --input. --quality standard, --fps 30, --gpu.
    run_cmd(
        [
            "npx", "hyperframes", "render",
            "--input", str(work_dir),
            "--output", str(out_silent),
            "--fps", str(VIDEO_FPS),
            "--quality", "standard",
            "--gpu",
        ],
        cwd=RENDERER_DIR,
        stage="render.hyperframes",
    )
    if not out_silent.exists():
        raise RuntimeError(f"hyperframes did not produce {out_silent}")
    return out_silent


# ============================================================================
# 9. Mux audio + video
# ============================================================================

def mux_final(silent_video: Path, audio: Path, final_mp4: Path) -> Path:
    """Combine silent video + mixed audio -> H.264/AAC final.mp4 and verify dims/fps."""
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
    if (w, h) != (VIDEO_WIDTH, VIDEO_HEIGHT):
        raise RuntimeError(f"final.mp4 is {w}x{h}, expected {VIDEO_WIDTH}x{VIDEO_HEIGHT}")
    if abs(fps - VIDEO_FPS) > 0.5:
        raise RuntimeError(f"final.mp4 fps={fps:.2f}, expected {VIDEO_FPS}")
    log.info("[%s] OK %dx%d @ %.1ffps duration=%.2fs",
             stage, w, h, fps, float(info["format"]["duration"]))
    return final_mp4


# ============================================================================
# 10. Thumbnail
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


# ============================================================================
# 11. caption.md
# ============================================================================

def write_caption_md(
    script: dict[str, Any],
    music_track: dict[str, Any] | None,
    *,
    slug: str,
    date_str: str,
    out_md: Path,
) -> Path:
    stage = "caption"
    parts = [
        f"# {slug} — {date_str}",
        "",
        "## Instagram Reels caption",
        "",
        script["caption_ig"].strip(),
        "",
        "## YouTube Shorts title + description",
        "",
        f"**Title:** {script['headline'].strip()}",
        "",
        script["caption_yt"].strip(),
        "",
        "## Source",
        "",
        f"{script['source_url']} — {script['source_handle']}",
        "",
    ]
    if music_track:
        parts += [
            "## Music",
            "",
            f"\"{music_track.get('title') or music_track['relpath']}\""
            f" by {music_track.get('artist') or 'unknown'}"
            f" — {music_track.get('license_url') or 'license unknown'}",
        ]
        if music_track.get("attribution_text"):
            parts += ["", music_track["attribution_text"]]
        parts.append("")
    out_md.write_text("\n".join(parts), encoding="utf-8")
    log.info("[%s] OK %s", stage, out_md.name)
    return out_md


# ============================================================================
# 12. metadata.json
# ============================================================================

def write_metadata(
    *,
    out_json: Path,
    script: dict[str, Any],
    music_track: dict[str, Any] | None,
    voice: str,
    final_mp4: Path,
    render_started_at: float,
) -> Path:
    duration = media_duration_sec(final_mp4)
    size_bytes = final_mp4.stat().st_size
    payload = {
        "draft_id": script["draft_id"],
        "item_id": script["item_id"],
        "rendered_at": utcnow_iso(),
        "render_duration_sec": round(time.time() - render_started_at, 2),
        "video_duration_sec": round(duration, 2),
        "video_size_bytes": size_bytes,
        "fps": VIDEO_FPS,
        "width": VIDEO_WIDTH,
        "height": VIDEO_HEIGHT,
        "codec_video": VIDEO_CODEC,
        "codec_audio": AUDIO_CODEC,
        "source_url": script["source_url"],
        "source_handle": script["source_handle"],
        "screenshot_url": script["screenshot_subject"],
        "voiceover_voice_id": voice,
        "tts_engine": "kokoro-82m",
        "captions_engine": f"faster-whisper-{WHISPER_MODEL_DEFAULT}",
        "music_mood": script["music_mood"],
        "music_track": music_track["relpath"] if music_track else None,
        "music_license": music_track.get("license") if music_track else None,
        "music_license_url": music_track.get("license_url") if music_track else None,
        "quality_gate_status": script["quality_gate_status"],
        "quality_gate_reasons": script.get("quality_gate_reasons", []),
        "inauthentic_content_risk": script.get("inauthentic_content_risk"),
    }
    out_json.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out_json


# ============================================================================
# 13. Cleanup intermediates
# ============================================================================

def cleanup_intermediates(queue_dir: Path, *, keep: bool) -> None:
    stage = "cleanup"
    if keep:
        archive = queue_dir / "_intermediates"
        archive.mkdir(exist_ok=True)
        moved = 0
        for child in queue_dir.iterdir():
            if child.is_dir() or child.name in KEEP_AFTER_CLEANUP or child.name == "_intermediates":
                continue
            shutil.move(str(child), archive / child.name)
            moved += 1
        log.info("[%s] kept %d intermediates under %s/", stage, moved, archive.name)
        return
    removed = 0
    for child in queue_dir.iterdir():
        if child.is_dir():
            # never remove the hyperframes work dir wholesale — leave for re-render
            continue
        if child.name not in KEEP_AFTER_CLEANUP:
            try:
                child.unlink()
                removed += 1
            except OSError:
                pass
    log.info("[%s] removed %d intermediate files", stage, removed)


# ============================================================================
# Main pipeline
# ============================================================================

def render_post(
    *,
    post_dir: Path,
    queue_dir: Path,
    skip_render: bool,
    keep_intermediates: bool,
    force_manual_review: bool,
) -> dict[str, Any]:
    started = time.time()
    queue_dir.mkdir(parents=True, exist_ok=True)
    date_str, slug = slug_from_post_dir(post_dir)

    voice = os.environ.get("KOKORO_VOICE", KOKORO_DEFAULT_VOICE)

    # 1. Inputs
    script, source_meta, branding = load_inputs(
        post_dir, force_manual_review=force_manual_review,
    )

    # 2. Screenshot
    screenshot_path = capture_screenshot(
        script["screenshot_subject"], queue_dir / "source_screenshot.png",
    )

    # 3. Voiceover
    voiceover_mp3 = generate_voiceover(
        script["voiceover_script"],
        queue_dir / "voiceover.mp3",
        voice=voice,
        target_duration_sec=int(script["voiceover_duration_sec"]),
    )

    # 4. Captions
    words = transcribe_captions(voiceover_mp3, queue_dir / "words.json")
    write_srt(words, queue_dir / "captions.srt")

    # 5. Music
    music = pick_music(script["music_mood"])

    # 6. Mix
    mixed_audio = mix_audio(
        voiceover_mp3, music, queue_dir / "audio.mp3",
        duration_sec=int(script["voiceover_duration_sec"]),
    )

    # 7. Stage Hyperframes (always — useful for iterative debugging without --skip-render)
    work_dir = queue_dir / "hyperframes"
    stage_hyperframes_dir(
        template_html=DEFAULT_TEMPLATE,
        work_dir=work_dir,
        script=script,
        source_meta=source_meta,
        branding=branding,
        words=words,
        screenshot_path=screenshot_path,
        audio_path=mixed_audio,
    )
    if skip_render:
        log.warning("[render] --skip-render set; skipping Hyperframes invocation + mux + thumbnail")

    final_mp4 = queue_dir / "final.mp4"
    if not skip_render:
        # 8. Render
        silent_video = render_video(work_dir, queue_dir / "final-video.mp4")

        # 9. Mux
        mux_final(silent_video, mixed_audio, final_mp4)

        # 10. Thumbnail
        extract_thumbnail(final_mp4, queue_dir / "thumbnail.jpg")

    # 11. caption.md (always — useful even without final mp4)
    write_caption_md(
        script, music, slug=slug, date_str=date_str,
        out_md=queue_dir / "caption.md",
    )

    # 12. metadata.json
    if final_mp4.exists():
        write_metadata(
            out_json=queue_dir / "metadata.json",
            script=script, music_track=music, voice=voice,
            final_mp4=final_mp4, render_started_at=started,
        )
    else:
        log.info("[meta] skipping metadata.json (final.mp4 not produced)")

    # 13. Cleanup
    if final_mp4.exists():
        cleanup_intermediates(queue_dir, keep=keep_intermediates)

    elapsed = time.time() - started
    summary = {
        "slug": slug,
        "date": date_str,
        "queue_dir": str(queue_dir),
        "final_mp4": str(final_mp4) if final_mp4.exists() else None,
        "elapsed_sec": round(elapsed, 2),
        "voice": voice,
        "music_track": music["relpath"] if music else None,
        "skip_render": skip_render,
    }
    return summary


# ============================================================================
# CLI entrypoint
# ============================================================================

def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description="ai-news-shorts Layer 4 + 5 renderer (Hyperframes + Kokoro + ffmpeg)",
    )
    ap.add_argument(
        "--post-dir", type=Path, required=True,
        help="Path to posts/<date>/<slug>/ (must contain script.json + source_meta.json)",
    )
    ap.add_argument(
        "--queue-dir", type=Path, default=None,
        help="Output dir (default: queue/<date>/<slug>/)",
    )
    ap.add_argument(
        "--skip-render", action="store_true",
        help="Produce all intermediates without invoking Hyperframes (debug)",
    )
    ap.add_argument(
        "--keep-intermediates", action="store_true",
        help="Move intermediates to <queue-dir>/_intermediates/ instead of deleting",
    )
    ap.add_argument(
        "--force-manual-review", action="store_true",
        help="Render even if quality_gate_status != 'passed'",
    )
    ap.add_argument("--verbose", action="store_true")
    return ap.parse_args()


def main() -> int:
    args = parse_args()
    if args.verbose:
        log.setLevel(logging.DEBUG)
        for name in ("render", "render.cmd"):
            logging.getLogger(name).setLevel(logging.DEBUG)

    post_dir: Path = args.post_dir.resolve()
    if not post_dir.is_dir():
        log.error("post-dir does not exist: %s", post_dir)
        return 2

    date_str, slug = slug_from_post_dir(post_dir)
    queue_dir: Path = (
        args.queue_dir.resolve() if args.queue_dir
        else REPO_ROOT / "queue" / date_str / slug
    )

    log.info("=" * 72)
    log.info("render_post: %s/%s", date_str, slug)
    log.info("post-dir : %s", post_dir)
    log.info("queue-dir: %s", queue_dir)
    log.info("=" * 72)

    try:
        summary = render_post(
            post_dir=post_dir,
            queue_dir=queue_dir,
            skip_render=args.skip_render,
            keep_intermediates=args.keep_intermediates,
            force_manual_review=args.force_manual_review,
        )
    except Exception as e:
        log.exception("render_post failed: %s", e)
        return 1

    log.info("=" * 72)
    log.info("DONE in %.2fs", summary["elapsed_sec"])
    if summary["final_mp4"]:
        size_mb = Path(summary["final_mp4"]).stat().st_size / (1024 * 1024)
        dur = media_duration_sec(Path(summary["final_mp4"]))
        log.info("final.mp4: %s (%.2fs, %.2f MB)", summary["final_mp4"], dur, size_mb)
    log.info("voice    : %s", summary["voice"])
    log.info("music    : %s", summary["music_track"] or "(none)")
    log.info("queue-dir: %s", summary["queue_dir"])
    log.info("=" * 72)
    return 0


if __name__ == "__main__":
    sys.exit(main())

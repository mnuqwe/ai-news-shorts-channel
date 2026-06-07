"""Layer 4/5 audio helpers — music selection, license enforcement, duration probe.

Tiny utility module imported by ``scripts/render_post.py`` (Layer 4 renderer)
to pick a background music track for a post, verify it is cleared for commercial
use, and read its duration via ``ffprobe``.

Design intent
-------------
- **Stdlib + ffprobe only.** No mutagen, no librosa. ffprobe is already a hard
  dep of the renderer (it shells out to ffmpeg), so adding ffprobe is free.
- **Fail loud, fail safe.** Any unverified track returns ``False`` from
  :func:`verify_license` — the renderer must treat that as a hard stop, not a
  warning, or we leak un-licensed audio into a public post.
- **Deterministic-ish.** :func:`pick_music` uses ``random.choice``; pass a
  seeded ``random.Random`` instance for reproducible test runs.

Public API
----------
- pick_music(mood, music_root=..., rng=None) -> Optional[Path]
- verify_license(track_path, license_json) -> bool
- compute_duration_sec(audio_path) -> float
"""

from __future__ import annotations

import json
import random
import subprocess
from pathlib import Path
from typing import Optional

# Repo root is two levels up from this file (scripts/audio_helpers.py).
_REPO_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_MUSIC_ROOT = _REPO_ROOT / "assets" / "music"
_DEFAULT_LICENSE_JSON = _DEFAULT_MUSIC_ROOT / "license.json"

# Filenames containing this token are template stand-ins, not real tracks.
_PLACEHOLDER_TOKEN = "PLACEHOLDER"

# Audio extensions we accept. Match the README's stated preference.
_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".ogg", ".flac"}

# Valid moods — must stay in sync with scripts/post_helpers._VALID_MOODS and
# schemas/script.schema.json. Hard-coded here to keep this module dep-free.
_VALID_MOODS = ("chill", "hype", "serious", "neutral")
_FALLBACK_MOOD = "neutral"


def _list_real_tracks(folder: Path) -> list[Path]:
    """Return audio files in ``folder`` that are not placeholders."""
    if not folder.is_dir():
        return []
    return sorted(
        p
        for p in folder.iterdir()
        if p.is_file()
        and p.suffix.lower() in _AUDIO_EXTS
        and _PLACEHOLDER_TOKEN not in p.name
    )


def pick_music(
    mood: str,
    music_root: Path = _DEFAULT_MUSIC_ROOT,
    rng: Optional[random.Random] = None,
) -> Optional[Path]:
    """Pick a random non-placeholder track for ``mood``.

    Falls back to the ``neutral`` folder if the requested mood folder is empty
    (or the mood string is unrecognized). Returns ``None`` only when neutral is
    also empty — the caller must handle that case (typically: render with no
    music bed).

    Parameters
    ----------
    mood : str
        One of ``chill``, ``hype``, ``serious``, ``neutral``. Anything else is
        treated as ``neutral``.
    music_root : Path
        Override for tests. Defaults to ``<repo>/assets/music/``.
    rng : random.Random, optional
        Pass a seeded RNG for reproducible picks in tests.
    """
    chooser = rng if rng is not None else random
    target_mood = mood if mood in _VALID_MOODS else _FALLBACK_MOOD

    candidates = _list_real_tracks(music_root / target_mood)
    if not candidates and target_mood != _FALLBACK_MOOD:
        candidates = _list_real_tracks(music_root / _FALLBACK_MOOD)

    if not candidates:
        return None
    return chooser.choice(candidates)


def verify_license(track_path: Path, license_json: Path = _DEFAULT_LICENSE_JSON) -> bool:
    """Confirm a track is registered in ``license.json`` and cleared for commercial use.

    Returns ``True`` only when **all** of the following hold:

    - ``license_json`` exists and parses as ``{"tracks": [...]}``
    - A row's ``filename`` matches ``track_path`` relative to the music root
      (e.g. ``"neutral/lofi-sunrise.mp3"``)
    - That row has ``commercial_use_ok: true``
    - The filename does not contain the placeholder token

    Any I/O or parse error returns ``False`` — never raises. The renderer
    should treat ``False`` as a hard stop.
    """
    if _PLACEHOLDER_TOKEN in track_path.name:
        return False
    if not license_json.is_file():
        return False

    try:
        data = json.loads(license_json.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False

    tracks = data.get("tracks") if isinstance(data, dict) else None
    if not isinstance(tracks, list):
        return False

    # Match on path relative to the music root (the directory holding license.json).
    music_root = license_json.parent
    try:
        rel = track_path.resolve().relative_to(music_root.resolve()).as_posix()
    except ValueError:
        return False

    for row in tracks:
        if not isinstance(row, dict):
            continue
        if row.get("filename") == rel and row.get("commercial_use_ok") is True:
            return True
    return False


def compute_duration_sec(audio_path: Path) -> float:
    """Return the duration of an audio file in seconds via ``ffprobe``.

    Raises ``FileNotFoundError`` if ``ffprobe`` is not on PATH, ``RuntimeError``
    if probing fails (corrupt file, unsupported codec, etc.).
    """
    if not audio_path.is_file():
        raise FileNotFoundError(f"audio file not found: {audio_path}")

    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    except FileNotFoundError as e:
        raise FileNotFoundError("ffprobe not found on PATH; install ffmpeg") from e
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"ffprobe failed for {audio_path}: {e.stderr.strip()}") from e

    out = result.stdout.strip()
    try:
        return float(out)
    except ValueError as e:
        raise RuntimeError(f"ffprobe returned non-numeric duration {out!r}") from e

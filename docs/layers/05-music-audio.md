# Music & Audio Layer
> Layer: 05-music-audio | Project: ai-news-shorts | Last updated: 2026-06-06

> ⚠️ **As-built differs from this spec.** The music library is currently **empty** (all `assets/music/<mood>/` folders hold only `.gitkeep`; `license.json` has one `PLACEHOLDER` row), so `pick_music()` returns `None` and animated carousel covers auto-downgrade to static. Live mixing is `render_helpers.mix_audio` — loudnorm **−16 LUFS voiceover / −22 LUFS music** with sidechain ducking, output **MP3** (not `select_music.py`/`final_audio.wav`). The license gate is **warn-only** in the live path; `scripts/audio_helpers.py` (which documents a strict `commercial_use_ok` hard-stop) is **dead code** for rendering and even keys on the wrong field (`'filename'` vs the real `'file'`). See [`../architecture/AS-BUILT.md`](../architecture/AS-BUILT.md) §8.2 and §13.

## Purpose

This layer provides the **non-voice audio bed** for every short — primarily background music, secondarily sound effects (SFX) and audio post-processing (loudness normalization + ducking). Its job is to make a 30–60 second tweet-screenshot+voiceover short feel like a piece of produced media instead of a dry slideshow, **without ever causing a Content ID claim, a YouTube Partner Program (YPP) demonetization, or an Instagram copyright strike.**

**Why this is a dedicated layer (and not a footnote in render):**

1. **Music licensing is the single largest cause of automated revenue loss on short-form video.** YouTube's Content ID and Instagram's copyright matching scan every upload. Even a 4-second snippet of a chart song flips ad revenue to the rights-holder (YT) or mutes the audio (IG). On a daily-posting channel, one bad track will quietly bleed every monetized post until it's manually fixed.
2. **"Free" platform-supplied music is a trap for monetizing channels.** YouTube's Audio Library is split into Creative Commons / royalty-free tracks (broadly OK) and an attribution-required pool; many tracks are licensed *for use on YouTube* and **not cleared for cross-posting to Instagram Reels.** Instagram's in-app music library is explicitly licensed for *personal*, non-promotional use — a monetizing AI-news channel is, by Meta's own definition, a business account and is restricted to the smaller "Meta Sound Collection" library inside Reels (UNVERIFIED in 2026 specifics; vendor-claim sourced from anchor §3.4 and Meta help docs as of 2024–25).
3. **The pipeline must produce one master MP4** that gets manually posted to *both* IG Reels and YT Shorts. That means the music must be cleared on **both** platforms simultaneously. Built-in libraries fail this test by design.
4. **Audio post-processing (loudness + ducking) is platform-specific.** YouTube targets ~-14 LUFS integrated; Instagram targets ~-14 to -16 LUFS (UNVERIFIED — Meta does not publish a public spec). If voiceover and music aren't mixed correctly, the platform's own loudness normalization will pump the music *up* and bury the voice, which destroys the "original commentary" signal that YT Inauthentic Content policy requires (anchor §3, claims #8–11).

So this layer owns three distinct concerns:
- **Sourcing:** where the music files come from and what license they carry.
- **Selection:** how the right track gets picked for a given short, automatically.
- **Mixing:** how voiceover + music + SFX become one balanced audio track.

## Inputs / Outputs (contract)

**Inputs (from drafting layer 03 + voiceover layer 04):**
- `voiceover.wav` — narrated commentary, mono or stereo, 16-bit/44.1kHz minimum (from layer 04).
- `script.json` containing:
  - `mood` ∈ {`chill`, `hype`, `serious`, `neutral`, `curious`} — LLM-tagged from the draft.
  - `duration_sec` — target final length, used to pick a track of sufficient length.
  - `voice_active_segments` — list of `[start_sec, end_sec]` where voice is talking, used for sidechain ducking.
- `sfx_cues` (optional) — list of `{at_sec, sfx_id}` for whoosh/pop transitions.

**Outputs (to render/assembly layer 06):**
- `final_audio.wav` — mixed bed at platform-target loudness (-14 LUFS integrated, -1 dBTP true-peak ceiling), stereo, 48kHz, 16-bit. This is the audio track that gets muxed onto the video.
- `audio_manifest.json`:
  ```json
  {
    "music_track": "library/chill/lofi_focus_03.mp3",
    "music_license": "Pixabay Content License (royalty-free, commercial OK, no attribution required)",
    "music_attribution_required": false,
    "music_attribution_text": null,
    "sfx_used": ["whoosh_01", "pop_03"],
    "loudness_integrated_lufs": -14.0,
    "true_peak_dbtp": -1.0,
    "ducking_applied": true,
    "voiceover_lufs": -16.0,
    "music_lufs_under_voice": -28.0,
    "music_lufs_solo": -18.0
  }
  ```
- The license fields flow forward into the caption-draft sink so the operator can paste any required attribution into the post description.

**Hard contract rules:**
- Output audio MUST be ≤ -1 dBTP (true peak) — both YT and IG normalize down for over-peaking content, which tanks perceived loudness vs. competitor videos.
- Output audio MUST be at least -14 LUFS integrated. Quieter than that and platform normalization makes the short sound timid.
- Music MUST come from a library where the license string is logged in `audio_manifest.json`. **No untracked music files in the system.** This is the audit trail if a Content ID claim ever lands.

## Recommended primary stack

**Tier-0 starter (recommended for first 90 days, until ~1K followers):**

| Concern | Recommendation | Cost |
|---|---|---|
| Music sourcing | **Pixabay Music** (manual download → curated local library of 25–30 tracks) | $0 |
| SFX sourcing | **freesound.org** (CC0 + CC-BY tracks, pre-curated 15–20 stings/whooshes/pops) | $0 |
| Loudness normalization | **ffmpeg `loudnorm` filter** (EBU R128 two-pass) | $0 |
| Music ducking | **ffmpeg `sidechaincompress`** filter | $0 |
| Selection logic | Python script keyed on `mood` field → random shuffle within mood folder | $0 |
| **Total** | | **$0/mo** |

**Reasoning — why Pixabay Music is the primary, not Uppbeat or Epidemic:**

1. **Pixabay Content License explicitly clears commercial use on YouTube and Instagram with no attribution requirement** (UNVERIFIED 2026, but verified directly on `pixabay.com/service/license-summary/` in 2024–25 — the license text reads: "free to use without attribution… in commercial and non-commercial projects… on social media"). This eliminates the per-track attribution toil that Uppbeat free tier requires.
2. **No account, no API key, no rate limit** on the human side. The operator picks 25–30 tracks once, drops them in `library/music/<mood>/`, and the curation is done. This is a one-time effort of ~2 hours.
3. **Zero recurring cost.** A solo project that hasn't crossed monetization thresholds shouldn't be paying $9–30/month for music it can get free with the same legal coverage.
4. **The catch (and why this is a starter, not a forever stack):** Pixabay tracks are popular — other AI-news creators use them. There's a non-zero probability that two channels using the same Pixabay track triggers a *false-positive* Content ID claim (Pixabay licenses are valid; some uploaders have re-uploaded Pixabay tracks to YT under their own monetization, which causes Content ID to misfire). YT's dispute process resolves these in ~7 days, but they're an annoyance. This risk is the trigger to upgrade to Tier 1.

**Tier-1 upgrade (recommended at ~1K followers / first monetized post):**

Switch primary music source to **Uppbeat paid ($6.99/mo Premium)** OR **Epidemic Sound Personal ($9-12/mo, UNVERIFIED 2026 pricing)**.
- **Uppbeat Premium** removes attribution, includes Content ID clearance keys (per-track tokens you submit to YT to pre-clear), and explicitly covers IG Reels and YT Shorts. UNVERIFIED 2026 pricing — listed on `uppbeat.io/pricing` as $6.99/mo annual / $9.99/mo monthly in 2024–25.
- **Epidemic Sound Personal** is the de-facto standard for monetized YT creators because of its takedown-protection guarantee: if a third party falsely claims ES music on your video, ES legal handles the dispute. UNVERIFIED 2026 pricing — listed at $9–12/mo Personal in 2024–25 on `epidemicsound.com/pricing`.
- **Decision rule:** Uppbeat if catalog breadth and price matter most; Epidemic if you want bulletproof legal support during disputes.

**Audio post-processing stays on ffmpeg.** Don't pay for Auphonic ($11/mo) until daily volume crosses ~5 posts/day or quality complaints surface — ffmpeg's `loudnorm` (EBU R128 two-pass) is genuinely competitive with Auphonic for spoken-word content (UNVERIFIED — based on community A/B comparisons; ffmpeg outputs measurably hit the same -14 LUFS / -1 dBTP targets).

## Alternatives (and why not)

### Music sources rejected as primary

**1. YouTube Audio Library (free)**
- *Why considered:* Genuinely free, decent catalog (~5K tracks), built into YT Studio.
- *Why rejected:* The cross-platform problem. YT Audio Library tracks are licensed by Google for use *in YouTube videos*. Re-uploading the same MP4 to Instagram Reels operates outside that license grant. Some YT Audio Library tracks are CC-BY which *do* extend to IG, but you'd have to filter the library and maintain that filter — at which point Pixabay is simpler. Also, ~30% of YT Audio Library tracks require attribution in the description, which adds caption-template complexity.
- *Verdict:* Useful as a **secondary fallback** if Pixabay catalog gets stale; not the primary.

**2. Free Music Archive (FMA)**
- *Why considered:* Large catalog, often-CC0 or CC-BY tracks, free, well-known.
- *Why rejected:* License is **per-track and inconsistent.** Some tracks are CC-BY-NC (non-commercial only) and would be a YPP violation; some are CC-BY-SA which forces share-alike on derivatives, which is incompatible with a monetized video. Auditing each track is more work than just using Pixabay where the whole library is one consistent license.
- *Verdict:* Skip unless you have time to manually audit each track.

**3. Uppbeat free tier**
- *Why considered:* Catalog quality is high, designed for short-form creators, includes Content ID safety keys.
- *Why rejected as primary:* The **mandatory credit string in description** on the free tier is operator toil — every caption template needs the boilerplate appended, and YT/IG description character budgets are real (YT Shorts 100-char preview, IG 2200 chars but engagement drops past line 4). Pixabay has no such requirement. Uppbeat is the *paid* upgrade target, not the free starter.
- *Verdict:* Tier-1 paid candidate. Skip the free tier — its constraints aren't worth saving $7/mo over Pixabay's zero-friction free.

**4. Artlist ($16-30/mo, UNVERIFIED 2026 pricing)**
- *Why considered:* Unlimited catalog, all-platform commercial license, popular with serious creators.
- *Why rejected as primary:* **2x the price of Epidemic Sound Personal** for similar coverage. Artlist's main differentiation is the SFX library and 4K stock footage bundle, neither of which this pipeline needs (we have freesound.org for SFX; we don't use stock footage — the visuals are tweet screenshots).
- *Verdict:* Tier-2 only if Epidemic Sound's catalog becomes repetitive after 6+ months of daily posting.

**5. PremiumBeat / AudioJungle (pay-per-track, $10–50)**
- *Why rejected:* Pay-per-track models are misaligned with daily short-form. At 5–7 tracks/week × $20 = $400–600/mo. Subscription beats it on cost by an order of magnitude.
- *Verdict:* Skip entirely for this use case.

**6. Soundstripe ($16-25/mo, UNVERIFIED 2026 pricing)**
- *Why rejected:* No clear differentiator vs. Epidemic Sound at the same or higher price. Catalog is smaller (UNVERIFIED). Choose Epidemic over Soundstripe by default.

**7. AI-generated music — Suno (paid tier ~$8-24/mo)**
- *Why considered:* Generates novel tracks on demand, theoretically zero Content ID risk.
- *Why rejected:* Suno's commercial license **only ships with the Pro tier ($24-30/mo, UNVERIFIED 2026)**. Free and Basic tiers explicitly disallow commercial use. Also, Suno-generated music has its own legal cloud — a 2024 RIAA lawsuit (UNVERIFIED current status as of 2026-06-06) alleged Suno trained on copyrighted recordings, which puts the *license you bought from Suno* at theoretical legal risk if upstream rulings invalidate it. Not worth paying $24/mo + uncertainty when Pixabay is free and clean.
- *Verdict:* Hold for re-evaluation post-RIAA-lawsuit resolution.

**8. AI-generated music — Udio**
- *Why considered:* Same value prop as Suno, similar pricing.
- *Why rejected:* Same upstream lawsuit exposure as Suno (UNVERIFIED — 2024 RIAA suit named both). Same per-month cost. Same answer.

**9. AI-generated music — MusicGen (Meta, open-source, self-hosted, $0)**
- *Why considered:* Free, self-hosted, no recurring cost, no lawsuit exposure (Meta's own model, weights publicly released under MIT/CC-BY-NC depending on variant — UNVERIFIED license check needed for `facebook/musicgen-medium` 2026).
- *Why rejected as primary, but kept as Tier-2 experiment:* Inference cost. MusicGen-medium needs ~16GB VRAM for usable quality and ~1–2 minutes of compute per 30-second track on a consumer GPU. On the $5 VPS the rest of this pipeline runs on, it's not feasible. On a Mac M1/M2 with `mlx-audio` or similar, it's borderline OK. Quality-vs-time tradeoff is worse than just picking from Pixabay.
- *Verdict:* Defer. Revisit if a future cheap-GPU host (e.g. Modal, Replicate) gets MusicGen inference under $0.05/track and the operator wants brand-distinctive music.

### Audio processing alternatives rejected as primary

**Auphonic ($11/mo or free-with-2hr-limit)**
- *Why considered:* Best-in-class single-button loudness + leveling + noise reduction; API-driven.
- *Why rejected:* ffmpeg `loudnorm` covers 80% of the value at $0. The other 20% (denoise, deesser, dynamic leveling) matters more for podcast-length content than 30-60s shorts where the voiceover is already from a clean ElevenLabs synth or a good USB mic. Revisit at Tier-2.

**sox (Sound eXchange)**
- *Why considered:* Open-source, good ducking via `compand`.
- *Why rejected:* Same family as ffmpeg, but ffmpeg is already a dependency for video assembly (layer 06), so adding sox doubles the audio toolchain. ffmpeg's `sidechaincompress` does the same job.

**FFmpeg's `dynaudnorm` (vs. `loudnorm`)**
- *Why considered:* Faster single-pass operation.
- *Why rejected:* `dynaudnorm` is a dynamic-range *compressor*, not an EBU R128 loudness normalizer. It doesn't hit a precise integrated-LUFS target. Use `loudnorm` (two-pass) for the master output.

## Tool comparison table

| Tool | Type | License coverage (YT + IG) | Attribution req'd? | Catalog size | Cost / month | Automation feasibility (1-5) | Setup effort (1-5) | Notes |
|---|---|---|---|---|---|---|---|---|
| **Pixabay Music** | Royalty-free library | YT + IG commercial OK | No | ~30K tracks (UNVERIFIED) | $0 | 5 (curate once, shuffle script) | 1 (download + folder) | **Recommended Tier-0.** Some catalog overlap with other creators → rare false-positive CID. |
| **YouTube Audio Library** | Platform-supplied | YT only (cross-post to IG questionable) | ~30% of tracks | ~5K | $0 | 4 (must filter by attribution flag) | 2 | Cross-platform license uncertainty disqualifies as primary. |
| **Free Music Archive** | CC-licensed library | Per-track varies (CC0 / BY / BY-SA / BY-NC) | Per-track | ~150K (UNVERIFIED) | $0 | 2 (per-track audit required) | 4 | Skip; license inconsistency is a trap. |
| **Uppbeat (free)** | Royalty-free library | YT + IG commercial OK | Yes (free tier) | ~5K (UNVERIFIED) | $0 | 3 (caption template needs credit injection) | 2 | Free-tier credit toil > savings. |
| **Uppbeat (Premium)** | Royalty-free library | YT + IG commercial OK + CID safety key | No | ~5K | $6.99/mo (UNVERIFIED 2026) | 5 | 2 | **Recommended Tier-1 budget option.** |
| **Epidemic Sound (Personal)** | Royalty-free library | YT + IG + TikTok cleared, takedown protection | No | ~40K (UNVERIFIED) | $9-12/mo (UNVERIFIED 2026) | 5 | 2 | **Recommended Tier-1 premium option.** Best legal backstop. |
| **Artlist** | Royalty-free library | All platforms commercial | No | ~25K (UNVERIFIED) | $16-30/mo (UNVERIFIED 2026) | 5 | 2 | Tier-2 if catalog repetition becomes an issue. |
| **Soundstripe** | Royalty-free library | All platforms commercial | No | ~10K (UNVERIFIED) | $16-25/mo (UNVERIFIED 2026) | 5 | 2 | No differentiator vs. Epidemic; skip. |
| **PremiumBeat / AudioJungle** | Pay-per-track | All platforms commercial (per-license) | No | Large | $10–50/track | 2 | 3 | Wrong cost model for daily output. |
| **Suno (Pro)** | AI-generated | Commercial OK (Pro+ only) | No | Generative | $24-30/mo (UNVERIFIED 2026) | 4 (API exists) | 3 | Upstream lawsuit risk; defer. |
| **Udio (Pro)** | AI-generated | Commercial OK (Pro+ only) | No | Generative | ~$24/mo (UNVERIFIED 2026) | 4 | 3 | Same lawsuit exposure as Suno. |
| **MusicGen (self-hosted)** | AI-generated, OSS | Per Meta license (UNVERIFIED commercial OK 2026) | No | Generative | $0 + GPU compute | 3 | 5 | Defer until cheap GPU inference is available. |
| **freesound.org** | CC SFX library | CC0 + CC-BY (per-track) | Some | ~600K SFX | $0 | 4 (filter CC0 only) | 2 | **Recommended SFX source.** |
| **ZapSplat** | Free SFX library | Free with account, attribution on free tier | Yes (free) | ~120K | $0 free / $5/mo Gold | 4 | 2 | Secondary SFX source. |
| **ffmpeg `loudnorm`** | OSS audio processing | n/a | n/a | n/a | $0 | 5 | 3 | **Recommended primary processor.** |
| **Auphonic** | Cloud audio processing | n/a | n/a | n/a | $0 free (2hr) / $11/mo | 5 (REST API) | 2 | Tier-2 upgrade for batch quality. |
| **sox** | OSS audio processing | n/a | n/a | n/a | $0 | 4 | 3 | Redundant with ffmpeg. |

## Detailed implementation

### 1. Library structure

One-time setup. Operator manually picks 25–30 Pixabay tracks across moods, plus 15–20 freesound.org SFX. Filesystem layout:

```
ai-news-shorts/
  assets/
    music/
      chill/
        lofi_focus_01.mp3       # Pixabay, license logged in license.json
        lofi_focus_02.mp3
        ...
      hype/
        electronic_drive_01.mp3
        ...
      serious/
        cinematic_minor_01.mp3
        ...
      neutral/
        ambient_pad_01.mp3
        ...
      curious/
        playful_pluck_01.mp3
        ...
      license.json              # one-time written audit trail
    sfx/
      whoosh/
        whoosh_short_01.wav
        whoosh_short_02.wav
      pop/
        pop_01.wav
      ding/
        notification_01.wav
      sfx_license.json
```

`license.json` example (committed to repo for audit):
```json
{
  "library_version": "v1.2026-06-06",
  "tracks": [
    {
      "file": "chill/lofi_focus_01.mp3",
      "title": "Lofi Focus",
      "artist": "Pixabay user 'foo'",
      "source_url": "https://pixabay.com/music/...",
      "license": "Pixabay Content License",
      "license_url": "https://pixabay.com/service/license-summary/",
      "commercial_ok": true,
      "attribution_required": false,
      "attribution_text": null,
      "downloaded_at": "2026-06-06"
    }
  ]
}
```

This file is the legal audit trail. When a Content ID claim arrives, you grep the manifest and reply to the dispute with the license URL.

### 2. Music selection (mood → track)

The drafting layer (03) emits a `mood` enum on every script. The selection logic:

```python
# /Users/mnuqwe/Desktop/workspace-hub/personal/ai-news-shorts/src/audio/select_music.py
import json, random, subprocess
from pathlib import Path

LIBRARY_ROOT = Path("assets/music")
RECENT_TRACKS_FILE = Path(".cache/recent_music.json")
RECENT_WINDOW = 7  # don't reuse a track within last 7 posts

def select_track(mood: str, target_duration_sec: float) -> dict:
    mood_dir = LIBRARY_ROOT / mood
    if not mood_dir.exists():
        mood_dir = LIBRARY_ROOT / "neutral"  # fallback

    candidates = list(mood_dir.glob("*.mp3"))
    if not candidates:
        raise RuntimeError(f"Empty music library for mood={mood}")

    # Filter by duration — track must be at least target + 2s
    valid = [c for c in candidates if _duration(c) >= target_duration_sec + 2]
    if not valid:
        valid = candidates  # fall back; we'll loop the track if needed

    # Avoid recently-used tracks
    recent = _load_recent()
    fresh = [c for c in valid if str(c) not in recent[-RECENT_WINDOW:]]
    if not fresh:
        fresh = valid

    chosen = random.choice(fresh)
    _record_recent(chosen)

    license_data = _lookup_license(chosen)
    return {
        "path": str(chosen),
        "duration_sec": _duration(chosen),
        **license_data,
    }

def _duration(path: Path) -> float:
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path)
    ])
    return float(out.strip())

def _load_recent() -> list:
    if RECENT_TRACKS_FILE.exists():
        return json.loads(RECENT_TRACKS_FILE.read_text())
    return []

def _record_recent(path: Path):
    recent = _load_recent()
    recent.append(str(path))
    RECENT_TRACKS_FILE.parent.mkdir(parents=True, exist_ok=True)
    RECENT_TRACKS_FILE.write_text(json.dumps(recent[-50:]))

def _lookup_license(path: Path) -> dict:
    manifest = json.loads((LIBRARY_ROOT / "license.json").read_text())
    rel = path.relative_to(LIBRARY_ROOT)
    for t in manifest["tracks"]:
        if t["file"] == str(rel):
            return {
                "license": t["license"],
                "attribution_required": t["attribution_required"],
                "attribution_text": t.get("attribution_text"),
            }
    raise RuntimeError(f"No license entry for {path}")
```

**Why this design:**
- Deterministic-but-rotated selection: same `mood` doesn't always pick the same track, but recent tracks are blocked for 7 posts so the channel doesn't sound like a one-trick pony.
- License lookup is mandatory at selection time — if a track is in the folder but not in `license.json`, the run fails. This forces the operator to maintain the manifest and prevents legally-untracked music from leaking into output.
- Falls back to `neutral/` mood if the LLM emits an unknown mood string.

### 3. Audio mixing pipeline (ffmpeg one-shot)

The full audio assembly is a single ffmpeg invocation that:
1. Loads voiceover.
2. Loads selected music track.
3. Loops music if shorter than target (rare — selection step prefers tracks ≥ duration+2s).
4. Trims music to target duration with 0.3s fade-in / 1.5s fade-out.
5. Sidechain-ducks music by ~10 dB whenever voice is active.
6. Mixes voice + ducked music.
7. Two-pass `loudnorm` to hit -14 LUFS integrated, -1 dBTP true peak, 11 LU range.

### Concrete code/config snippets

**Pass 1 — measure (analysis):**
```bash
ffmpeg -i voiceover.wav -af loudnorm=I=-14:TP=-1:LRA=11:print_format=json -f null -
```
This prints a JSON block (input_i, input_tp, input_lra, input_thresh, target_offset). Capture those values.

**Pass 2 — apply, with sidechain ducking and music mix:**

```bash
# Variables (from selection step)
VO=voiceover.wav                # from layer 04
MUSIC=assets/music/chill/lofi_focus_01.mp3
DURATION=42.0                   # from script.json
OUT=final_audio.wav

# Measured values from pass 1 (substitute real numbers):
MEAS_I=-19.4
MEAS_TP=-2.1
MEAS_LRA=8.7
MEAS_THRESH=-30.5
TARGET_OFFSET=0.1

ffmpeg -y \
  -i "$VO" \
  -i "$MUSIC" \
  -filter_complex "
    [1:a]atrim=0:${DURATION},afade=t=in:st=0:d=0.3,afade=t=out:st=$(echo "$DURATION-1.5" | bc):d=1.5,volume=0.45[music_trim];
    [0:a]asplit=2[vo_main][vo_sc];
    [music_trim][vo_sc]sidechaincompress=threshold=0.05:ratio=8:attack=20:release=400:makeup=1[music_ducked];
    [vo_main][music_ducked]amix=inputs=2:duration=longest:dropout_transition=0:weights='1.0 0.7'[mixed];
    [mixed]loudnorm=I=-14:TP=-1:LRA=11:measured_I=${MEAS_I}:measured_TP=${MEAS_TP}:measured_LRA=${MEAS_LRA}:measured_thresh=${MEAS_THRESH}:offset=${TARGET_OFFSET}:linear=true[final]
  " \
  -map "[final]" \
  -ar 48000 -ac 2 -c:a pcm_s16le \
  "$OUT"
```

**What each filter node does:**
- `atrim=0:${DURATION}` — cut music to exact target length.
- `afade=in/out` — gentle 0.3s fade-in, 1.5s fade-out so the track doesn't end abruptly when the voice stops.
- `volume=0.45` — pre-attenuate music so it sits roughly 7 dB below voiceover *before* ducking. Tuned empirically; -7 dB raw + ~10 dB ducking when voice is active = 17 dB under voice during speech, 7 dB under during pauses.
- `asplit` — fork voice into two streams: one for the final mix, one as the sidechain detector.
- `sidechaincompress=threshold=0.05:ratio=8:attack=20:release=400:makeup=1` — when voice exceeds threshold (linear 0.05 ≈ -26 dBFS), compress music by ratio 8:1 with 20ms attack and 400ms release. This is the "ducking" — music ducks the moment voice starts, holds quiet, then returns to bed level ~400ms after voice ends.
- `amix=weights='1.0 0.7'` — mix voice at full weight, music at 70% (extra safety on top of the volume node).
- `loudnorm` two-pass with measured values — the `measured_*` params come from pass 1 so loudnorm operates linearly (no dynamic-range damage). Output hits exactly I=-14 LUFS, TP=-1 dBTP.

**For SFX overlays** (whoosh on slide-in, pop on punctuation):
```bash
# Add SFX inputs:
SFX1=assets/sfx/whoosh/whoosh_short_01.wav
SFX1_AT=2.5  # seconds into the timeline

# Inside filter_complex, add before the final amix:
# [2:a]adelay=${SFX1_AT}000|${SFX1_AT}000,volume=0.6[sfx1];
# Then include sfx1 in the amix inputs and bump weight string accordingly.
```

For more than 2-3 SFX it's cleaner to render the SFX bus as a separate mixdown first, then mix `[voice] + [music_ducked] + [sfx_bus]` in the final stage.

**Manifest emission:**

```python
# /Users/mnuqwe/Desktop/workspace-hub/personal/ai-news-shorts/src/audio/mix.py (sketch)
import json, subprocess, re

def measure_lufs(path):
    out = subprocess.check_output(
        ["ffmpeg", "-i", path, "-af", "loudnorm=I=-14:TP=-1:LRA=11:print_format=json",
         "-f", "null", "-"],
        stderr=subprocess.STDOUT
    ).decode()
    # Parse JSON block at end of stderr
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", out, re.DOTALL)
    return json.loads(m.group(0))

def mix(voice_path, music_path, duration, out_path, music_license_data):
    measured = measure_lufs(voice_path)
    # ... build ffmpeg cmd with measured values, run it ...
    # Verify output
    final_meas = measure_lufs(out_path)
    manifest = {
        "music_track": music_path,
        "music_license": music_license_data["license"],
        "music_attribution_required": music_license_data["attribution_required"],
        "music_attribution_text": music_license_data.get("attribution_text"),
        "loudness_integrated_lufs": float(final_meas["output_i"]),
        "true_peak_dbtp": float(final_meas["output_tp"]),
        "ducking_applied": True,
        "voiceover_lufs": float(measured["input_i"]),
    }
    return manifest
```

### 4. SFX selection

SFX is opt-in per script. The drafting layer emits 0–3 `sfx_cues`. Common cues:
- `whoosh` at slide transitions (every new tweet screenshot).
- `pop` on emphasized words (LLM tags `[POP]` markers in script).
- `ding` on the closing CTA frame.

Curate ~15–20 SFX from freesound.org (filter by `license:"Creative Commons 0"` to skip attribution headache):
- 5 whooshes of varying length (0.3s–1.0s).
- 4 pops/clicks (0.05–0.2s).
- 3 dings/notifications.
- 3 ambient-tail beds (for "thoughtful pause" moments).

Folder layout already shown above. Selection is `random.choice()` within the cue type.

### 5. Caption-side attribution handling

If a track *does* require attribution (e.g. you mix in a Uppbeat-free track during catalog gaps), `audio_manifest.json` carries `attribution_text`. The caption-draft layer (07) appends it to the description before the post is dropped into the manual-posting queue. Format:

```
🎵 Music: "Lofi Focus" by Foo (Uppbeat) — uppbeat.io/t/foo/lofi-focus
```

This keeps the legal trail explicit and human-readable.

## Cost ladder (Tier 0 / Tier 1 / Tier 2)

### Tier 0 — $0/mo (recommended start, first 90 days, < 1K followers)
- **Music:** Pixabay Music (manual library of ~30 tracks). $0.
- **SFX:** freesound.org CC0-filtered (~20 sounds). $0.
- **Processing:** ffmpeg `loudnorm` + `sidechaincompress`. $0.
- **Backup music source:** YT Audio Library (CC-BY filtered) for catalog refresh. $0.
- **Total:** $0/mo.
- **When to leave this tier:** You hit 1K followers on either platform, OR you receive your first Content ID claim (false-positive on Pixabay catalog overlap), OR catalog repetition becomes audibly noticeable in viewer comments.

### Tier 1 — $7-12/mo (recommended at 1K followers / first ad revenue)
Replace Pixabay primary with one of:
- **Uppbeat Premium ($6.99/mo annual, UNVERIFIED 2026):** broader catalog, no attribution, includes per-track Content ID safety keys. Best for solo creators who want zero CID friction at the lowest price.
- **Epidemic Sound Personal ($9-12/mo, UNVERIFIED 2026):** larger catalog, takedown legal protection (ES handles disputes on your behalf). Best for creators who anticipate dealing with claims.

Keep ffmpeg processing. Keep freesound.org SFX.

- **Total:** $7-12/mo.
- **When to leave this tier:** Daily volume crosses ~5 posts/day (catalog repetition returns despite paid library), OR audio-quality complaints in comments, OR you start running batch-renders >10 at a time and want batch loudness API.

### Tier 2 — $26-40/mo (multi-post-per-day, monetization-mature)
- **Music:** Epidemic Sound Personal+ tier or Artlist ($16-25/mo, UNVERIFIED 2026) — unlimited catalog plus stems for re-mixing if you ever want to layer tracks.
- **Processing:** Auphonic Premium ($11/mo, 9 hr/mo, UNVERIFIED 2026) for batch normalization with leveling and noise reduction beyond ffmpeg's `loudnorm`. Use for hero posts; keep ffmpeg for the daily grind.
- **Optional:** Suno Pro ($24-30/mo, UNVERIFIED 2026) for occasional brand-distinctive AI-generated tracks **only after** RIAA lawsuit clarity.
- **SFX:** ZapSplat Gold ($5/mo, UNVERIFIED 2026) if SFX library breadth becomes a bottleneck.
- **Total:** $26-40/mo (depending on combination).

### Cross-tier carry-overs
- The `license.json` audit trail design is the same across all tiers — never change the schema.
- ffmpeg pipeline is the same across all tiers — Auphonic is an *additional* path, not a replacement, used only for hero content.
- Folder layout (`assets/music/<mood>/`) is identical across tiers; you swap source files in place.

## Decision matrix

**Q: Pixabay vs. Uppbeat free vs. YT Audio Library for the Tier-0 start?**
- Pixabay: zero attribution, zero account, broad commercial coverage. **Pick this.**
- Uppbeat free: attribution required → caption template overhead.
- YT Audio Library: cross-platform license uncertainty → fail.

**Q: When is the right time to upgrade to paid (Tier 1)?**
Trigger any one of:
1. First Content ID false-positive on Pixabay catalog overlap.
2. Channel hits 1K followers on either platform.
3. First sponsorship payment lands (you have non-zero revenue, $9/mo is rounding error).

**Q: Uppbeat Premium vs. Epidemic Sound Personal at Tier 1?**
- Pick **Uppbeat Premium** if cost-per-month is the active constraint and you're confident in disputing claims yourself.
- Pick **Epidemic Sound Personal** if you'll lose sleep over a YT claim email and want a vendor's legal team in your corner. The ~$3-5/mo premium is cheap insurance.

**Q: Local ffmpeg vs. Auphonic for processing?**
- ffmpeg until daily volume > 5/day or quality complaints surface.
- Auphonic for batch-normalize-overnight workflow once you're producing more than you can hand-tune.

**Q: AI-generated music — when?**
- Not yet. RIAA / Suno / Udio litigation needs to settle. Until then, the legal coverage you bought from these vendors is theoretically reversible.
- Self-hosted MusicGen: when an inference host gets per-track cost under $0.05 AND you have a brand sound that off-the-shelf catalogs can't deliver. Neither is true today.

**Q: Should I just use IG/YT in-app music libraries?**
- No. They're licensed for personal/non-commercial use *on that specific platform*. A monetizing channel that cross-posts the same MP4 to both platforms violates both license grants.

**Q: Should the LLM in layer 03 pick the *specific track*, or only the mood?**
- Only the mood. Track selection is random shuffle within mood folder for two reasons: (1) the LLM doesn't know your library, and giving it the list every prompt is token-expensive; (2) random rotation prevents the channel from sounding monotonic. Mood-only also keeps the prompt template stable as you swap library files in/out.

## Failure modes and mitigations

| Failure | Likelihood | Impact | Detection | Mitigation |
|---|---|---|---|---|
| **Content ID claim on Pixabay track (false positive)** | Medium | Revenue diversion on YT, possible IG mute | YT Studio "Copyright" tab; IG notification | Pre-run Content ID dispute boilerplate citing Pixabay license URL from `license.json`. Resolve in ~7 days. |
| **YT Inauthentic Content demonetization** (anchor §3, claims #8-#11) | High if voiceover layer fails | Total YPP loss on the channel | YT Studio monetization status | Music layer can't fix this — but make sure music never *covers* the voiceover. Sidechain ducking + LUFS targeting in this layer is the technical defense. |
| **Music louder than voice in final output** | Medium | Voiceover unintelligible → "meaningful difference" test fails | Manual A/B listen on first 10 posts; automated LUFS check post-mix | `audio_manifest.json` records voice + music LUFS separately; CI assert `voice_lufs > music_lufs_solo + 2`. |
| **Track shorter than target duration** | Low (selection filters this) | Music ends abruptly mid-short | Selection step length-check | Selection logic filters tracks `< target+2s`; fallback loops the track with `aloop`. |
| **License manifest drift (track in folder, not in license.json)** | Medium operator-error | Legally untracked audio in production | Selection step raises on missing manifest entry | Hard fail in code. Force operator to update manifest. |
| **freesound.org track is CC-BY-NC (slipped through filter)** | Low | Legal exposure on monetized content | Manual audit | Filter at download time using `license:"Creative Commons 0"` query parameter; double-check in license.json. |
| **Loudness drift across catalog (some tracks loud, some quiet)** | High raw, near-zero after `loudnorm` | Inconsistent perceived loudness | LUFS check on every render | The two-pass `loudnorm` *is* the mitigation — every output hits -14 LUFS regardless of input track. |
| **Sidechain detector misfires on voiceover breaths/silence** | Low-medium | Music pumps audibly | Manual spot-check | Tune `threshold`, `attack`, `release` once on a representative clip. Listed values (0.05 / 20 / 400) are a good default for ElevenLabs voiceovers. |
| **Auphonic / cloud processor goes down (Tier 2)** | Low | Render queue stalls | API timeout | Always keep ffmpeg fallback path; never make Auphonic load-bearing. |
| **DMCA on a tweet *visual* causes co-takedown of MP4** (cross-layer) | Low | Single-post removal | YT/IG notification | Music layer logs are unaffected; just re-render the next short. |
| **Mood field missing from script (drafting layer bug)** | Low | Selection raises | Smoke tests | Fallback to `neutral/` folder on unknown mood (already in selection code). |
| **Stale recent-tracks cache leads to all tracks being "recent"** | Low | Selection raises | Test | `if not fresh: fresh = valid` fallback in selection code. |
| **All voiceover ends up at very different LUFS in different renders** | Medium | Inconsistent listener experience | LUFS check | Two-pass `loudnorm` handles. Verify by logging both pre- and post- LUFS in `audio_manifest.json` and alerting on `output_i` outside [-14.5, -13.5]. |
| **Track license URL goes 404 years later** | Low | Audit broken | Periodic link check | Save a copy of the license HTML page next to `license.json` for tracks with non-Pixabay licenses. Pixabay license is hosted on a stable URL. |

## Open questions

1. **What's the actual 2026 IG Reels music license for business accounts?** Anchor §3.4 marks IG music licensing as UNVERIFIED in detail. Need a primary-doc check on Meta's "Music Guidelines" 2026 to confirm whether the in-app library is usable on IG Business accounts that cross-post to YT. Until verified, assume *not* and stick with external Pixabay/Uppbeat/Epidemic.
2. **Is the YT Audio Library cross-posting OK?** Google's documentation is clearer about *what license each track has within YT* than about whether the same track is licensed for re-distribution on IG. Need to email YT Audio Library support to confirm. Until then, Pixabay primary is the conservative call.
3. **Suno / Udio commercial license stability post-RIAA suit.** As of 2026-06-06 the lawsuit status is UNVERIFIED. If the suits settle in 2026 with rights-holder licensing deals, AI-generated music becomes legally cleaner and the cost calculus shifts.
4. **Is ElevenLabs voiceover loud/quiet enough that ducking parameters need re-tuning per voice?** Default `threshold=0.05` is set for a "Rachel"-style voice at default ElevenLabs settings. If layer 04 changes voice or stability, re-measure on 5 sample clips and re-tune.
5. **Do IG and YT actually normalize to -14 LUFS in 2026, or has either tightened?** Industry trend through 2024-25 was -14 LUFS on YT, ~-14 to -16 on IG (UNVERIFIED). Recheck on a measurement service like Loudness Penalty annually.
6. **MusicGen self-hosted on Mac M-series (mlx-audio) — is it good enough for the bottom 20% of "filler" posts?** Worth a one-day spike. Free tier of brand-distinctive music is a viable Tier-1.5 if quality is acceptable.
7. **Auphonic API automation feasibility:** does the Auphonic API support webhook-driven batch with `presets` so we can fire-and-forget post-render? UNVERIFIED — anchor mentions $11/mo but doesn't engineer the integration.
8. **SFX library curation: is 15–20 SFX enough, or does that cause sonic-fingerprint repetition (every short has the same whoosh)?** Operator-feel call after first 30 posts. Can grow to 40-50 SFX without much cost.
9. **Should the project standardize on stereo (-14 LUFS, 48kHz, 16-bit) for *both* YT and IG?** YT is fine with stereo; IG Reels accepts stereo but mostly plays back through phone speakers in mono. UNVERIFIED whether IG mono-summing causes any phase weirdness with the sidechain-ducked stereo bed.
10. **License manifest in version control — what about the actual MP3 files?** They're ~3-5MB each × 30 tracks = ~150MB. Probably belongs in Git LFS or an S3 bucket pointed at by `license.json`, not committed directly. Decision deferred to architecture layer.

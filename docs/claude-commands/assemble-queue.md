---
description: Render today's Layer 3 drafts into publishable 9:16 MP4s via Hyperframes + Kokoro + ffmpeg
---

Take every `script.json` under `posts/<today>/` (Layer 3 output), run it through `scripts/render_post.py`, and produce `queue/<today>/<slug>/final.mp4` plus caption/thumbnail/metadata. This is Layer 4 (asset assembly) + the music-mix portion of Layer 5. The renderer composes a 1080×1920 H.264 video at 30fps via Hyperframes (HTML+GSAP → headless Chrome → ffmpeg), TTS via Kokoro-82M, source screenshot via Playwright, captions via faster-whisper, and a music bed mixed with `ffmpeg loudnorm` + `sidechaincompress` ducking.

Cost target: $0/month marginal — every tool is local/OSS.

## Step 1: Pre-flight checks

```bash
cd ~/Desktop/workspace-hub/personal/ai-news-shorts-channel && date -u +%F
```

Use the UTC date this prints as `<today>` for the rest of the steps. Do NOT use `date +%F` (local time) — late-evening PT runs would otherwise target the wrong-day folder.

Then verify inputs and tooling:

```bash
cd ~/Desktop/workspace-hub/personal/ai-news-shorts-channel && \
  ls -d "posts/$(date -u +%F)"/*/ 2>/dev/null | head -5 && \
  echo "---" && \
  ls -d "posts/$(date -u +%F)"/*/script.json 2>/dev/null | wc -l | tr -d ' '
```

```bash
cd ~/Desktop/workspace-hub/personal/ai-news-shorts-channel && \
  test -d renderer/node_modules/hyperframes && echo "hyperframes: OK" || echo "hyperframes: MISSING"
```

```bash
cd ~/Desktop/workspace-hub/personal/ai-news-shorts-channel && \
  .venv/bin/python -c "from kokoro import KPipeline; print('kokoro: OK')" 2>&1 | tail -1
```

Stop conditions:

- If no subdirectories exist under `posts/<today>/` or zero `script.json` files were found, stop and tell the operator: "No drafts for today. Run `/draft-top-3` first."
- If `renderer/node_modules/hyperframes` is `MISSING`, stop and tell the operator: "Hyperframes not installed. Run `cd renderer && npm install` then re-run `/assemble-queue`."
- If the Kokoro import line does not end with `kokoro: OK`, stop and tell the operator: "Kokoro TTS not importable in `.venv`. Run `.venv/bin/pip install kokoro soundfile` then re-run `/assemble-queue`. Full error above."

Do not proceed past this step if any pre-check failed. The renderer script is expensive (TTS + headless Chrome) and a missing dep will fail every post identically.

## Step 2: Enumerate today's drafts

List every directory under `posts/<today>/` that contains a `script.json`. Skip any whose `script.json` has `quality_gate_status == "failed"` (Layer 3 should never write `failed` for v1, but guard anyway). Items with `quality_gate_status == "manual_review"` ARE rendered — the operator triages at the preview stage, not here.

```bash
cd ~/Desktop/workspace-hub/personal/ai-news-shorts-channel && \
  for d in "posts/$(date -u +%F)"/*/; do
    test -f "$d/script.json" || continue
    slug=$(basename "$d")
    status=$(.venv/bin/python -c "import json; print(json.load(open('$d/script.json')).get('quality_gate_status','pending'))")
    echo "$slug $status"
  done
```

Use this list as the work queue for Step 3. Print it to chat so the operator sees what's about to render.

## Step 3: Render each post

For each slug in the queue, run the renderer and capture both stdout and stderr. Do NOT halt the batch on a single failure — log it and move on. The renderer is responsible for: TTS (Kokoro), screenshot (Playwright), Hyperframes composition, caption burn-in (faster-whisper word timestamps), music selection from `infra/music/` by `script.json.music_mood`, and the final ffmpeg mix with loudnorm (-16 LUFS voiceover, -18 LUFS music) + sidechaincompress ducking.

```bash
cd ~/Desktop/workspace-hub/personal/ai-news-shorts-channel && \
  .venv/bin/python scripts/render_post.py --post-dir "posts/$(date -u +%F)/<slug>/" 2>&1
```

Run this once per slug. Expected runtime per post on M-series Mac: 60-180 seconds (TTS is real-time-ish, headless Chrome render is the bulk). Capture the exit code:

- **Exit 0**: success. Read `queue/<today>/<slug>/metadata.json` to get `duration_sec`, `file_size_bytes`, and `music_track`. Record one-line digest entry: `<slug>: ✓ rendered to queue/<today>/<slug>/final.mp4 (<duration>s, <size_mb>MB, music: <track>)`.
- **Non-zero exit**: failure. Extract the last 6-10 lines of stderr (the actionable tail — Python tracebacks, ffmpeg errors, or Playwright timeouts usually end there). Record: `<slug>: ✗ FAILED — <error excerpt>`. Continue to the next slug.

Do not delete the per-slug `queue/<today>/<slug>/_intermediates/` folder on failure — it contains partial outputs (TTS WAV, screenshot PNG, caption JSON) that the operator may want to inspect or salvage.

## Step 4: Verify outputs for successful renders

For each slug that exited 0, sanity-check the four expected output files exist and are non-empty:

```bash
cd ~/Desktop/workspace-hub/personal/ai-news-shorts-channel && \
  for f in final.mp4 caption.md thumbnail.jpg metadata.json; do
    p="queue/$(date -u +%F)/<slug>/$f"
    test -s "$p" && echo "  $f: OK ($(wc -c <"$p" | tr -d ' ') bytes)" || echo "  $f: MISSING or EMPTY"
  done
```

If any of the four is missing or empty for a post the renderer claimed succeeded, downgrade that slug to FAILED in the digest with reason `post-render verify: <missing files>`.

Also verify `final.mp4` duration is within 2 seconds of `script.json.voiceover_duration_sec`. ffprobe reports the actual duration:

```bash
cd ~/Desktop/workspace-hub/personal/ai-news-shorts-channel && \
  ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 \
    "queue/$(date -u +%F)/<slug>/final.mp4"
```

If actual duration differs from `voiceover_duration_sec` by more than 2 seconds, do NOT mark as failed — the operator may have intentionally tightened the script. Surface it in the digest as a soft warning: `<slug>: ⚠ duration drift <expected>s expected vs <actual>s actual`.

## Step 5: Final digest

Print a scannable summary. Format:

```
Layer 4 batch: <today>
Attempted: N | Succeeded: M | Failed: N-M

Successes:
1. <slug> — <duration>s, <size_mb>MB, music: <track>
   path: queue/<today>/<slug>/final.mp4
2. ...

Failures:
- <slug> — <one-line error>
  intermediates: queue/<today>/<slug>/_intermediates/

Warnings (if any):
- <slug>: ⚠ duration drift 38s expected vs 42s actual

Next step: open `queue/<today>/<slug>/final.mp4` in QuickTime to review. Caption files are in `caption.md`. Post manually to IG Reels and YT Shorts.
```

If `Succeeded == Attempted` and there are zero warnings, drop the empty Failures and Warnings sections — keep the digest tight.

If `Attempted == 0` (the queue from Step 2 was empty despite passing pre-checks — e.g., every `script.json` was `failed`), report: `Layer 4 batch: 0 drafts eligible to render. Check posts/<today>/*/script.json quality_gate_status fields.`

## Tips

- **AirDrop the final.mp4 to your phone.** Caption text is in `caption.md` (IG and YT variants separated by a heading) — copy/paste into the IG/YT app.
- **If a post failed**, check `queue/<today>/<slug>/_intermediates/` for partial outputs (TTS WAV, screenshot PNG, caption JSON). The slug folder is preserved on failure precisely so you can inspect or salvage parts without re-running TTS from scratch.
- **Re-render a single post** by deleting just that slug's `queue/<today>/<slug>/` directory and re-running `/assemble-queue` — the renderer is idempotent, all other slugs will be skipped if their `final.mp4` already exists and is newer than `script.json`.
- **Music feels off?** Open `script.json` and change `music_mood` (`chill` / `hype` / `serious` / `neutral`), delete that slug's queue folder, re-run.
- **Duration too long for IG (45s cap) or YT (60s cap)?** Trim `voiceover_script` in `script.json` (re-estimate at ~150 wpm: `round(words / 2.5)`), update `voiceover_duration_sec`, delete that slug's queue folder, re-run.

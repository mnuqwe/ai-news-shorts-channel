# Reel Studio — bring-your-own-media reel maker

**Date:** 2026-07-05
**Status:** approved, ready for implementation plan

## Problem

Export-to-Reel turns a *discovered* carousel slide into a 9:16 reel — the media
and copy come from an autonomously discovered story. There is no path for the
operator to bring their **own** media (a video they shot/found) and turn it into
a branded BinaryFeed reel with the same template + SEO caption.

Reel Studio fills that gap: **you provide the media, the tool makes the reel.**

## Goal

A new **Reel Studio** dashboard page where the operator:

1. Uploads a video or image from the browser.
2. Gets a heading + subheading **auto-generated from a frame of the media**
   (Claude vision), immediately on upload.
3. Optionally adds a short **topic line** to regenerate with better grounding.
4. Edits any field freely (all auto-gen is optional).
5. Renders a 9:16 reel through the existing `carousel-reel` template.
6. Gets an SEO Instagram caption (the reel's description) with a Copy button.

Non-goals: batching, discovery, scheduling, multi-slide carousels. One reel at a
time from one uploaded asset.

## Reuse (already built, unchanged)

- `scripts/make_reel.py` — renders one slide as a 9:16 reel; already takes
  `--media/--title/--body/--duration/--output` and writes `<stem>.caption.md`.
- `renderer/templates/carousel-reel/` — the reel layout.
- `scripts/pipeline/caption.py` — `generate_reel()` (text-only reel copy) and
  `generate_reel_caption()` (SEO caption).

## Output layout

Each reel is self-contained in a timestamped folder:

```
output/reel-studio/<YYYY-MM-DD-HHMMSS>/
  media.<ext>          # the uploaded video/image
  frame.png            # extracted frame used for vision (video only)
  reel.mp4             # the rendered 9:16 reel
  reel.caption.md      # SEO caption (written by make_reel)
```

It surfaces in the Produce gallery as its own item (the scanner already treats a
dir with a `reel_*`/`.mp4` final artifact as a post; `reel.mp4` qualifies).

## Component 1 — vision generator (new capability)

New function in `scripts/pipeline/caption.py`:

```python
def generate_reel_text_from_media(frame_path: Path, topic: str | None = None) -> dict:
    """Return {'title': ..., 'body': ...} — reel heading + subheading generated
    by looking at a frame of the media (Claude vision), optionally grounded by a
    short topic line. Never raises; returns {} on total failure."""
```

- Reads `frame_path`, base64-encodes it, sends an Anthropic **vision** message
  (image block + text prompt). Prompt reuses the reel-copy rules: lighter
  SEO-first heading (<=6 words, lead with the named entity), one short body line,
  `NO_EM_DASH_RULE`. When `topic` is given, it's added as the grounding context
  ("this clip is about: <topic>").
- Output parsed with the existing `_parse_slide` (HEADING/BODY), sanitized with
  `strip_em_dashes`.

**Fallback chain (never blocks the page):**
1. Vision (needs `ANTHROPIC_API_KEY`; the `claude` CLI can't take images).
2. On no-key / vision error: if `topic` is non-empty, fall back to the existing
   text-only `generate_reel({"title": topic, "body": ""})`.
3. Else return `{}` → the UI leaves the fields blank for manual entry.

Vision model: the current Sonnet id already used in caption.py
(`claude-sonnet-4-5`), which supports image input.

## Component 2 — frame extraction

Small helper (in the server or a shared util):
- **Video** → `ffmpeg -ss <t> -i media -frames:v 1 frame.png` (reuse the
  `_extract_thumbnail` pattern from `make_grouped_carousel.py`; grab ~1s in).
- **Image** → use the file directly as the frame.

## Component 3 — API endpoints (server.py)

- `GET /reel-studio` → serve `reel_studio.html`. Nav link added to every page's
  `<nav>` (all dashboard HTML files).
- `POST /api/reel-studio/upload` (multipart: `file`) →
  - create `output/reel-studio/<id>/`, save as `media.<ext>` (validate ext is a
    known image/video type),
  - extract `frame.png`,
  - run `generate_reel_text_from_media(frame)` (no topic yet),
  - return `{id, media_url, is_video, title, body}`.
- `POST /api/reel-studio/regenerate` `{id, topic}` → re-run the generator with the
  topic line; return `{title, body}`. (Does not save; UI fills the fields.)
- `POST /api/reel-studio/render` `{id, title, body, duration?}` → spawn
  `make_reel.py --media output/reel-studio/<id>/media.<ext> --title .. --body ..
  [--duration ..] --output output/reel-studio/<id>/reel.mp4`, streamed via the
  existing `_spawn` + `/api/runs/<id>/stream` SSE (same as Export-to-Reel).
- `GET /api/reel-studio/caption?id=` → read `output/reel-studio/<id>/reel.caption.md`.

**Safety:** extend the existing safe-dir guard so `output/reel-studio/` resolves
as an allowed base (mirrors `_safe_post_dir`); all `<id>` values validated as a
single path segment (no traversal). Upload size/type validated server-side.

## Component 4 — UI (reel_studio.html)

Single page, same visual language as `produce.html`:
- **Dropzone** (drag-drop or file-pick). On drop → upload → show media preview +
  auto-filled heading/subheading (or blank if vision unavailable).
- **Topic line** input with a **↻ Regenerate** action (optional).
- **Heading** + **Subheading** editable fields (pre-filled by auto-gen).
- **Duration** field (optional; blank = full clip / image hold), reusing reel rules.
- **🎬 Render reel** → streams the render log + live composite % (reuse the
  Export-to-Reel stream parsing).
- On done: reel preview + **caption box (editable) with 📋 Copy** (reuse the
  Export-to-Reel caption fetch/copy pattern).

## Testing

- `caption.generate_reel_text_from_media`:
  - no `ANTHROPIC_API_KEY` + topic given → falls back to text-only `generate_reel`.
  - no key + no topic → returns `{}` (blank fields).
  - vision output em-dashes stripped; HEADING/BODY parsed.
  (Mock the anthropic client + subprocess; never hit the network.)
- Frame extraction: image passthrough; video → a frame file is produced (skippable
  if ffmpeg absent, like existing tests).
- Endpoints: upload saves media + returns id/fields; render spawns the right argv;
  caption endpoint reads the file; safe-dir guard rejects traversal.
- Reuses existing `test_reel_caption.py` render/caption coverage.

## Risks / notes

- **Vision requires the API key.** Without it the page still works (topic-line
  fallback or manual entry); the UI should hint when auto-gen is unavailable.
- Uploaded media can be large; cap accepted size and stream to disk.
- `make_reel` already handles video vs image routing, duration clamping, progress,
  and caption — Reel Studio adds no new rendering logic.

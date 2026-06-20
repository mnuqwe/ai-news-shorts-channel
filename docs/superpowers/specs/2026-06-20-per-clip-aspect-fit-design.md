# Per-Clip Aspect-Ratio Fit — Design

**Date:** 2026-06-20
**Status:** Approved (brainstorm), pending implementation plan
**Surface:** Carousel inner slides only (cover unchanged)

## Problem

Downloaded clips arrive in mismatched aspect ratios (portrait 9:16, landscape
16:9, square) but each carousel slide renders at a fixed ratio (square 1080×1080
by default). The codebase fits media two different ways depending on which render
path runs:

- **Browser/template paths** (`carousel-cover`, `carousel-static`,
  `carousel-slide`) already **blur-fill**: a blurred, blown-up copy of the media
  fills the card behind a sharp, contained foreground. No dead bars.
- **The fast ffmpeg video-slide path** (`_composite_video_slide` in
  `make_grouped_carousel.py`) paints **flat grey letterbox bars**
  (`force_original_aspect_ratio=decrease` + `pad=...color=CARD_BG`). This is the
  only path that looks different, and it is the path that runs for video slides
  by default.

Beyond fixing that inconsistency, we want **per-clip control**: the ability to
choose, clip by clip, whether a slide crops to fill or blur-fills — with a smart
automatic default so most slides need no configuration.

## Goals

- One decision rule for fit, honored identically by the fast ffmpeg path and the
  browser fallback path.
- Two fit modes: `crop` (fill the card, cut overflow) and `blur` (whole frame
  sharp, blurred fill behind — no bars). The flat-grey-bars behavior is removed.
- A smart default (`auto`): crop when little is lost, blur-fill otherwise.
- A per-slide `fit:` override in the manifest.

## Non-Goals

- The carousel **cover** keeps its existing blur-fill; not in scope.
- No `contain` (flat-bars) mode — explicitly dropped.
- No CLI `--fit` flag (YAGNI; manifest field only for now).
- No clip normalization/transcode pre-pass; no ingest-time changes.
- No auto-selection of the carousel's target ratio.

## Decisions

| Question | Decision |
|---|---|
| Fit modes | `crop`, `blur` only |
| Default | `auto` — crop if crop-loss ≤ 20%, else blur |
| Override | per-slide `fit:` (`crop`/`blur`/`auto`) |
| Crop threshold | `CROP_LOSS_MAX = 0.20` |
| Surface | inner slides only (cover unchanged) |
| Architecture | shared decision helper, applied natively per path |

### Crop-loss math

Cropping to fill discards the same fraction whichever way the ratios differ:

```
loss = 1 − min(clip_r, target_r) / max(clip_r, target_r)
```

For a **square** target:

| Clip ratio | Crop loss | auto result |
|---|---|---|
| 1:1 | 0% | crop |
| 4:5 / 5:4 | 20% | crop (at threshold) |
| 3:4 / 4:3 | 25% | blur |
| 2:3 / 3:2 | 33% | blur |
| 9:16 / 16:9 | 44% | blur |

The three current film clips (9:16, 9:16, 16:9) all blur-fill under `auto` — the
content-protective outcome.

## Architecture

Approach: **shared decision helper, applied natively in each render path.** One
pure function decides the mode; each renderer applies it in its own idiom
(ffmpeg filtergraph vs. CSS `object-fit`). Rejected alternatives: a normalize
pre-pass (extra transcode, fights the fast path's purpose) and fixing only the
fast path (the fallback would diverge again — the very inconsistency we remove).

### Component 1 — `decide_fit()` (pure)

Lives in `scripts/make_grouped_carousel.py`. Single source of truth. No I/O.

```python
CROP_LOSS_MAX = 0.20

def decide_fit(clip_w, clip_h, target_w, target_h, override=None) -> str:
    """Return "crop" or "blur" for one slide.

    override: "crop" | "blur" force the result; None/"auto" auto-decides.
    Unknown clip dims (probe failed) → "blur" (never crop blind)."""
    if override in ("crop", "blur"):
        return override
    if not clip_w or not clip_h:
        return "blur"
    clip_r, targ_r = clip_w / clip_h, target_w / target_h
    lo, hi = sorted((clip_r, targ_r))
    crop_loss = 1 - lo / hi
    return "crop" if crop_loss <= CROP_LOSS_MAX else "blur"
```

Clip dimensions come from a one-time `ffprobe` per slide. The script already
probes duration via ffprobe (`_media_duration`); this adds a sibling that reads
`width,height` (or extends the existing probe).

### Component 2 — `fit:` override (data flow)

New optional per-slide manifest field:

```yaml
slides:
  - media: media/4-kungfupanda.mp4
    title: "Kung Fu Panda, for real"
    fit: crop            # crop | blur | auto  (default: auto)
    body: [...]
```

- `_slides_from_manifest`: parse `entry.get("fit")`, normalize to
  `{"crop","blur","auto"}`; anything else → `"auto"` (logged). Store as
  `slide["fit"]`.
- `_slides_from_args`: set `fit: "auto"` (CLI has no per-clip field).
- `_render_one_slide`: read `slide["fit"]`, probe the clip, call `decide_fit`,
  pass the resolved mode to whichever path runs.
- `engine._write_group_config`: stamp `"fit": "auto"` on every roundup slide
  (heterogeneous members → auto-decide is correct). No new draft fields.

### Component 3 — applying the resolved mode

**Fast ffmpeg path** (`_composite_video_slide`). Replace the current
`decrease,pad=...color=CARD_BG` with a branch on mode (`W,H` = detected card
rect):

```
crop:  [0:v]scale=W:H:force_original_aspect_ratio=increase,crop=W:H[card]
blur:  [0:v]split=2[bg][fg];
       [bg]scale=W:H:force_original_aspect_ratio=increase,crop=W:H,gblur=sigma=24[cbg];
       [fg]scale=W:H:force_original_aspect_ratio=decrease[cfg];
       [cbg][cfg]overlay=(W-w)/2:(H-h)/2[card]
```

Card-rect detection (probing the rendered plate) is unchanged; the resolved mode
only changes how the video scales into the rect.

**Browser fallback path** (`make_carousel.py` → `carousel-slide` template). The
template already blur-fills via `.media-bg`/`.media-fg`. Thread the resolved mode
through as `slide.fit` in the post-data; the boot script sets the foreground's
`object-fit`:

- `blur` → `object-fit: contain` (current behavior; blurred `.media-bg`
  backdrop shows through the letterbox area)
- `crop` → `object-fit: cover` AND hide `.media-bg` (`display: none`), since a
  cover-fit foreground fills the card and a visible backdrop could only bleed at
  sub-pixel edges

`make_carousel.py` passes `slide.fit` into the post-data payload; the template
reads it.

## Error Handling

- ffprobe fails / dims unreadable → `decide_fit` returns `blur` (safe; no blind
  crop).
- Invalid `fit:` value → normalized to `auto`, logged.
- Override always wins over auto, regardless of dims.

## Testing

Unit tests (style matches `tests/test_engine_headless.py`):

- **`decide_fit`** — square target: 1:1→crop, 4:5→crop (20% boundary), 3:4→blur,
  9:16→blur, 16:9→blur; override wins (crop on 16:9, blur on 1:1); unknown dims
  → blur; a non-square target (vertical 9:16 slide) computes loss correctly.
- **Manifest parsing** — `fit:` normalizes (`crop`/`blur`/`auto`); garbage →
  `auto`; missing → `auto`.
- **Production wiring** — `_write_group_config` stamps `fit: auto` per slide.

No pixel-level render assertions (ffmpeg/browser output isn't unit-testable
here). Verification: one live smoke render of the films carousel after
implementation — eyeball the 16:9 Kung Fu Panda slide (blur, no bars) and a
near-square clip forced to `crop`.

## Affected Files

| File | Change |
|---|---|
| `scripts/make_grouped_carousel.py` | `decide_fit` + `CROP_LOSS_MAX`; ffprobe dims; parse `fit:`; branch the fast-path filtergraph; thread mode into slow path |
| `scripts/make_carousel.py` | pass `slide.fit` into post-data |
| `renderer/templates/carousel-slide/index.html` | boot script sets `object-fit` from `slide.fit` |
| `scripts/pipeline/engine.py` | `_write_group_config` stamps `fit: auto` |
| `renderer/templates/TEMPLATES.md` | document `slide.fit` + per-slide `fit:` field |
| `tests/` | unit tests for `decide_fit`, parsing, production wiring |

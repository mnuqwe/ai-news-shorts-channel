# Carousel Template Visual Fixes

**Date:** 2026-06-20
**Scope:** CSS/JS-only fixes to the two carousel templates. No config-schema change;
`engine.py` and `make_carousel.py` are untouched.

## Problem

The rendered carousels (`output/autopilot/13acca178520`, `bd2ecfdc4988`, `0363745df600`)
show five visual defects:

1. **Headline left-aligned** on the cover while the kicker and hook above/below it are
   centered — the text column looks misaligned.
2. **Logo badge too large** (188×188 cover, 64×64 slide).
3. **Logo badge opaque** — a cream-filled circle with a drop shadow paints a hard disc
   over the media. Only `logo_mode: dark` is currently transparent.
4. **Badge overlaps source content** — at top-right of the media it lands on the tweet's
   own avatar / "⋯" menu in screenshot-type media.
5. **Letterboxing** — `object-fit: contain` floats screenshot media inside flat black
   bars, producing the "bland" look.

## Affected files

- `renderer/templates/carousel-static/index.html` — **the template that produced
  every June-20 output.** `engine.py` auto-downgrades `carousel-cover` → `carousel-static`
  whenever there is no music, so the frozen template is the real-world path. Has its
  own image/video swap and a frozen (empty) timeline.
- `renderer/templates/carousel-cover/index.html` — the animated variant (used only when
  music is present). A separate file from `carousel-static` despite the shared layout.
- `renderer/templates/carousel-slide/index.html`.

All three get the same fixes so the look is consistent regardless of which path runs.

## Changes

### Cover / static template

| # | Fix | Change |
|---|-----|--------|
| 1 | Center headline | `.headline` → add `text-align: center`. |
| 2 | Smaller logo | `.badge` `188×188` → `120×120`. |
| 3 | Transparent logo | `.badge` base CSS → `background: transparent`, remove `box-shadow`, for **all** modes. The boot script's per-mode branch (`dark`/`light`) no longer toggles a white circle; the correct dark-vs-light logo image is already chosen upstream by `_resolve_logo()`. |
| 4 | Move badge off content | Reposition from `top: 64px; right: 64px` to the **bottom-right of the media zone**, sitting just above the scrim (the quietest corner for tweet/article screenshots). |
| 5 | Kill letterboxing | **Blur-fill:** behind the real media layer (`object-fit: contain`, uncropped) add a duplicate image/video layer with `object-fit: cover` + heavy blur + dim. The flat-black bars become a contextual blurred backdrop. No content is cropped. |

### Slide template

| # | Fix | Change |
|---|-----|--------|
| 6 | Smaller + transparent logo | `.lockup .logo` `64×64` cream circle → `48×48`, `background: transparent`, no shadow. |
| 7 | Center body | `.body` → add `text-align: center`. |
| 8 | Kill letterboxing | Same blur-fill technique on `.media-wrap` (video uses a 2nd blurred `<video>` on its own track). |
| 9 | Drop redundant wordmark disc | When `logo_mode: hidden` or no logo image, hide the lockup circle entirely instead of rendering a cramped, clipped wordmark — the brand NAME already identifies the channel. (Found during verification: shrinking to 48px made the wordmark clip to "ARYFI".) |

### Both cover variants (follow-up)

| # | Fix | Change |
|---|-----|--------|
| 10 | Quieter kicker | `.kicker .label` (the `──── BINARYFEED ────` chyron) `font-weight: 800 → 600`, `font-size: 27px → 20px` so it reads as a subtitle, not a second headline. |

## Design rationale

- **Blur-fill over plain `object-fit: cover`:** a plain `cover` crops a tweet
  screenshot's edges and cuts off text. Blur-fill fills the bars while keeping the
  foreground media fully readable — the standard Reels/Shorts treatment.
- **No schema change:** all fixes live in the template HTML/CSS and the inline boot
  script. The YAML the orchestrator emits is unchanged, so the broader (separate)
  "config syntax" concern is out of scope here.

## Verification

Re-render one image carousel (from the `13acca178520` inputs) and the video carousel
(`0363745df600` inputs); eyeball `cover.png` and `slide_2.png` for: centered headline,
small transparent logo clear of the tweet UI, and no flat-black letterbox bars.

# Video Templates

Available templates for the `make-video`, `make_simple_video`, and `make_carousel` CLIs.
Select via `template: "<name>"` in your config YAML or `--template <name>` on the command line.

---

## `carousel-cover`

Instagram carousel cover — the scroll-stopping first slide, animated. "Broadcast dispatch" aesthetic with a heavy condensed headline. Driven by `scripts/make_carousel.py` (not the simple-video CLI).

| Input | Required |
|-------|----------|
| Cover image (`slides_dir/01.png|jpg`) | Yes |
| Music file | Yes |
| TTS / Voiceover | No |
| Auto-draft (Claude) | No |

**Output:** `cover.mp4` — **1080×1080 square**, ~8s, with music bed. (Inner carousel slides 2-N are a future phase; the YAML schema already anticipates them.)

**Layout zones (top → bottom):**
- **Media** — full-bleed photo/video, slow Ken Burns push, top ~68%, slight broadcast contrast
- **Brand badge** — circular logo (or wordmark) top-right of media
- **Carousel arrow** — `›` chevron on the right edge with a gentle nudge loop
- **Kicker rule** — brand name between two hairlines, trailing short token becomes a `[chip]` (e.g. `EVOLVING [AI]`)
- **Headline** — heavy condensed caps (Anton), auto-fit to fill the band edge-to-edge over a dark gradient scrim, slides up line-by-line
- **Hook** — "SWIPE FOR MORE" with a breathing pulse
- **Dots** — carousel position indicator (count = `total_slides`)

**Usage:**
```bash
.venv/bin/python scripts/make_carousel.py --config examples/carousel.yaml
```

```yaml
# carousel.yaml — paths resolve relative to the config file
slides_dir: ./carousel-slides    # folder with 01.png (cover); 02.. reserved for inner slides
music: ./track.mp3
duration: 8
total_slides: 7
brand:
  name: "EVOLVING AI"            # trailing short token → [chip]
  accent_color: "#2e7d5b"
  logo: ./logo.png               # optional circular badge; omitted → wordmark
cover:
  headline: "THIS 22-YEAR-OLD GRADUATE STUDENT BUILT A PIRATE WEBSITE WITH 88 MILLION SCIENTIFIC PAPERS..."
  hook: "SWIPE FOR MORE"
```

> Use a **clean subject photo** as `01.png` — the template overlays its own brand badge, so a photo with a logo already burned in will double up.

---

## `carousel-static`

The frozen sibling of `carousel-cover` — identical layout (media, badge, kicker chyron, condensed headline, swipe hook, dots) with **no animation**. Same `scripts/make_carousel.py` orchestrator with `--static` (or `mode: static` in YAML).

**Smart input detection (cover media = `slides_dir/01.*`):**

| Input media | Output |
|-------------|--------|
| Image (`.png/.jpg`) | `cover.png` — a still 1080×1080 image, no audio |
| Video (`.mp4/.mov`) | `cover.mp4` — video plays underneath, all overlays frozen, music optional |

**Usage:**
```bash
# static still from an image
.venv/bin/python scripts/make_carousel.py --config examples/carousel.yaml --static

# or set it in the YAML
# mode: static
```

Everything else (YAML schema, brand block, headline auto-fit, `[chip]` kicker) is identical to `carousel-cover`. Music is optional in static mode (only used when the media is a video).

---

## `simple-fade`

Minimal video: screenshot fades in with Ken Burns drift, plays music, fades to black.

| Input | Required |
|-------|----------|
| Screenshot (image file) | Yes |
| Music file | Yes |
| TTS / Voiceover | No |
| Auto-draft (Claude) | No |

**Visual:**
- Black → screenshot fade-in (1.5s) with subtle scale
- Slow Ken Burns pan across full duration
- Channel watermark (top-right)
- Fade to black (last 2s)
- Music with fade-in/fade-out

**Usage (CLI flags or `--config` both work):**
```bash
.venv/bin/python scripts/make_simple_video.py \
    --screenshot ./my-image.png \
    --music ./track.mp3 \
    --duration 20 \
    --template simple-fade
```

---

## `tweet-frame`

A screenshot presented like a gallery exhibit — clean framing, lifted off the background with a soft accent-colored glow. The polished version of "a screenshot, but presented properly." Fully branding-customizable via YAML.

| Input | Required |
|-------|----------|
| Screenshot (image file) | Yes |
| Music file | Yes |
| TTS / Voiceover | No |
| Auto-draft (Claude) | No |

**Visual:**
- Screenshot rises onto an invisible plinth (3D perspective lift) with a hairline frame + rounded corners
- Soft accent-colored aurora bloom behind the card; two drifting aurora blobs
- Luminous top-edge accent line draws across the card (the signature detail)
- Gentle breathing float through the hold
- Brand lockup (optional logo + accent dot + handle) at the bottom
- Mono credit watermark (top-right)
- Fade to black outro

**Branding (YAML `branding:` block, all optional):**
- `channel_handle` — @handle in the lockup + watermark
- `accent_color` — glow / accent-line / dot color (hex)
- `background` — atmosphere: `aurora-dark` | `spotlight` | `grain-mesh` | `solid-minimal`
- `font` — display font for the handle (any Google Fonts family; default Bricolage Grotesque)
- `logo` — optional logo image path, shown beside the handle

**Usage:**
```bash
.venv/bin/python scripts/make_simple_video.py --config examples/tweet-frame.yaml
```

```yaml
# tweet-frame.yaml — paths resolve relative to the config file
screenshot: ./tweet.png
music: ./track.mp3
duration: 18
template: tweet-frame
branding:
  channel_handle: "@ainewsshorts"
  accent_color: "#22d3ee"
  background: "aurora-dark"
  font: "Bricolage Grotesque"
  logo: ./logo.svg          # optional
```

---

## `news-reel`

Original AI news short template. Full-card scene swaps with voiceover and word-by-word captions.

| Input | Required |
|-------|----------|
| Screenshot | Yes |
| Music file | Optional (from `assets/music/`) |
| TTS / Voiceover | Yes (Kokoro) |
| Auto-draft (Claude) | Yes |

**Visual:**
- 5 full-screen cards: Hook → Source (Ken Burns) → Commentary → CTA → End
- Word-by-word burned-in captions (lower-third, accent color highlight)
- Channel watermark (top-right)
- Cards swap via opacity crossfade

**Usage:**
```bash
./make-video --config topic.yaml --template news-reel
```

---

## `diy-style`

Inspired by [@DIYSmartCode](https://youtube.com/@DIYSmartCode). Premium dark aesthetic with additive section reveals.

| Input | Required |
|-------|----------|
| Screenshot | Yes |
| Music file | Optional (from `assets/music/`) |
| TTS / Voiceover | Yes (Kokoro) |
| Auto-draft (Claude) | Yes |

**Visual:**
- Dark particle background (`#0a0f1a` → `#1a0a2e`)
- Source brand logo (top-center) — adapts to topic brand
- Channel watermark (top-right)
- Chaptered progress bar at bottom (segmented by section)
- Floating screenshot card with glow + border-top accent + 3D perspective tilt
- Section labels (monospace, uppercase, brand accent color)
- Headline with colored emphasis words
- Bullet points that build up one-by-one (staggered)
- Key stat pill badge
- Bold commentary text
- Word-by-word captions (lower-third)
- Sections are **additive** — fade in and stay, no full-card swaps

**Usage:**
```bash
./make-video --config topic.yaml --template diy-style
```

---

## Creating a new template

1. Create `renderer/templates/<name>/index.html`
2. Required HTML structure:
   ```html
   <div data-composition-id="<name>" data-start="0" data-width="1080" data-height="1920">
     <!-- your content with class="clip" elements -->
     <script id="post-data" type="application/json">{ /* placeholder */ }</script>
   </div>
   <script>
     const tl = gsap.timeline({ paused: true });
     // your animations...
     window.__timelines = window.__timelines || {};
     window.__timelines["<name>"] = tl;
   </script>
   ```
3. Your template reads from `window.POST_DATA` (injected at render time):
   ```json
   {
     "draft": { "hook", "headline", "body_bullets", "commentary", "cta", ... },
     "brand": { "display_name", "primary_color", "glow_color", "logo_path" },
     "branding": { "channel_handle", "accent_color" },
     "words": [{ "word", "start_sec", "end_sec" }],
     "assets": { "screenshot", "audio", "logo" },
     "render": { "width", "height", "fps", "duration_sec" }
   }
   ```
4. Use any fields you need, ignore the rest.
5. **Update this file** with your new template's documentation.
6. No Python changes needed — the CLI auto-discovers templates from this directory.

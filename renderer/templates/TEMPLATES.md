# Video Templates

Available templates for the `make-video`, `make_simple_video`, and `make_carousel` CLIs.
Select via `template: "<name>"` in your config YAML or `--template <name>` on the command line.

## BinaryFeed Design System (carousels)

All four carousel templates follow the **BinaryFeed Design System v1.0** — a pure-black
editorial look inspired by Apple Keynote / Linear / Stripe, where **the content is the
hero and BinaryFeed is the frame**. Shared layout language (top → bottom):

- **Header** — a gradient-ring grid logo + `BinaryFeed` wordmark, top-**left** (Inter SemiBold)
- **Media card** — the screenshot/video, framed in a rounded card (28px). This is the hero.
- **Category** — a small uppercase gradient kicker (e.g. `AI NEWS`, `RESEARCH`, `REDDIT DISCUSSION`)
- **Accent line** — a 120×4px gradient rule under the category
- **Headline** — big uppercase Inter ExtraBold (800), 95% line-height, auto-fit
- **Support** — 1–2 lighter Inter Medium sentences (#BDBDBD)
- **Footer** — small logo + `BinaryFeed` bottom-left; a gradient **page-counter pill** (`N / total`) bottom-right

The accent gradient (`#FF6A00 → #FF2D92 → #8B5CF6`) is used **only** for branding (logo
ring, category text, accent line, page pill) — never on content. Background is `#000000`.
Fonts are **Inter** (400/500/600/700/800), loaded from Google Fonts.

### Aspect ratio

Every carousel template supports a configurable aspect ratio via `ratio:` in the config
(or `--ratio` on the CLI). The design-system canvas is **4:5 (portrait)**; **square** also
fully supported. Keep every slide in one carousel on the **same** ratio.

| `ratio` value | Output | Use |
|---|---|---|
| `portrait` / `4:5` *(design default)* | 1080×1350 | feed carousel (taller, more reach) |
| `square` / `1:1` | 1080×1080 | feed carousel |
| `vertical` / `9:16` / `story` / `reel` | 1080×1920 | reels / stories |

```bash
.venv/bin/python scripts/make_carousel.py --config slide.yaml --slide --ratio portrait
```

### Category (`category`)

The gradient kicker label. Set it per slide (`slide.category` / `cover.category`) or let
the pipeline pick it: `auto_draft.py` emits a `category` for each post (one of `AI NEWS`,
`AI SERIES`, `RESEARCH`, `OPEN SOURCE`, `TOOLS`, `STARTUP`, `REDDIT DISCUSSION`,
`PRODUCT LAUNCH`), which the engine / `run_pipeline.py` thread into the slide config.

### Page counter (`page_index` + `total_slides`)

The bottom-right pill renders `page_index / total_slides`. In a grouped carousel these are
assigned automatically (cover = 1, slides = 2..N). Omit them for a standalone slide and the
pill is hidden.

---

## `carousel-cover`

BinaryFeed carousel cover — the first slide, **animated**. Black editorial layout (see the BinaryFeed Design System above): media card on top, then gradient category → accent line → big Inter headline → support, with a restrained entrance (media settles, then the text rises in sequence). Driven by `scripts/make_carousel.py` (not the simple-video CLI).

| Input | Required |
|-------|----------|
| Cover image (`slides_dir/01.png|jpg`) | Yes |
| Music file | Yes |
| TTS / Voiceover | No |
| Auto-draft (Claude) | No |

**Output:** `cover.mp4` — 4:5 (1080×1350) by default, ~8s, with music bed.

**Layout:** header (logo top-left) · media card (cover/fill by default; `cover.fit: contain` to show whole) · gradient category · accent line · uppercase Inter ExtraBold headline (auto-fit) · support sentence · footer + gradient page pill.

**Usage:**
```bash
.venv/bin/python scripts/make_carousel.py --config examples/carousel.yaml
```

```yaml
# carousel.yaml — paths resolve relative to the config file
slides_dir: ./carousel-slides    # folder with 01.png (cover media)
music: ./track.mp3
duration: 8
ratio: portrait                  # portrait|4:5 (default) | square|1:1 | vertical|9:16|story|reel
brand:
  name: "BinaryFeed"             # wordmark + footer text
cover:
  category: "AI SERIES"          # gradient kicker label (default "AI NEWS")
  headline: "ALVAR – THE UNSEEN CHAPTER TWO IS HERE"
  body: "The AI series that hit 90,000,000 views just dropped its next chapter."
  page_index: 1                  # page-counter pill (paired with total_slides)
  fit: cover                     # cover (default) | contain | blur
total_slides: 6                  # total pages → "1 / 6" pill
```

> Use a **clean subject image** as `01.png`. `cover.body` replaces the old `hook`; a bare "SWIPE FOR MORE" hook is dropped automatically (the design system has no swipe text).

---

## `carousel-static`

The frozen sibling of `carousel-cover` — identical BinaryFeed layout with **no animation**. Same `scripts/make_carousel.py` orchestrator with `--static` (or `mode: static` in YAML).

**Smart input detection (cover media = `slides_dir/01.*`):**

| Input media | Output |
|-------------|--------|
| Image (`.png/.jpg`) | `cover.png` — a still image, no audio |
| Video (`.mp4/.mov`) | `cover.mp4` — video plays in the card, all overlays frozen, music optional |

**Usage:**
```bash
.venv/bin/python scripts/make_carousel.py --config examples/carousel.yaml --static
```

```yaml
# carousel.yaml (same schema as carousel-cover) — paths relative to this file
slides_dir: ./carousel-slides    # 01.png / 01.jpg → still PNG; 01.mp4 / 01.mov → MP4
music: ./track.mp3               # OPTIONAL in static mode (only used for video media)
duration: 5                      # for video media; ignored for a still image
mode: static                     # alternative to the --static CLI flag
ratio: portrait                  # portrait|4:5 (default) | square|1:1 | vertical|9:16|story|reel
brand:
  name: "BinaryFeed"
cover:
  category: "AI NEWS"
  headline: "BIG MOVES IN AI THIS WEEK"
  body: "The stories everyone in tech is talking about."
  page_index: 1
total_slides: 6
```

Everything (header, headline auto-fit, page pill) is identical to `carousel-cover`. Music is optional in static mode (only used when the media is a video).

---

## `carousel-slide`

BinaryFeed carousel **inner slide** — the swipeable content pages that follow the cover. Same black editorial layout as the cover: header (logo top-left), a **rounded media card on top** (the hero), then gradient category → accent line → big Inter headline → support, with footer + page pill. Driven by `scripts/make_carousel.py` with `--slide` (or `kind: slide` in YAML).

**Text is always frozen.** Motion depends only on the media:

| Input media (`slides_dir/01.*`) | Output |
|---------------------------------|--------|
| Image (`.png/.jpg`) | `cover.png` — a still image, no audio |
| Video (`.mp4/.mov`) | `cover.mp4` — video plays inside the card, all text/branding frozen, music optional |

**Layout (top → bottom):** header · media card · category · accent line · heading · support · footer + page pill.

- **Heading** (`slide.heading`) — the big uppercase Inter ExtraBold hero line.
- **Support** (`slide.body`) — 1–2 lighter sentences. Heading + support auto-shrink together if long enough to crowd the card.
- **Category** (`slide.category`) — gradient kicker (hidden, with its accent line, when empty).
- **Fit** (`slide.fit`) — how the media fills the card: `contain` (default — show the screenshot **whole** on black), `crop` (fill edge-to-edge), or `blur` (whole frame over a blurred fill).
- **Page pill** (`slide.page_index` + `total_slides`) — `N / total` bottom-right; hidden if unset.

**Usage:**
```bash
.venv/bin/python scripts/make_carousel.py --config examples/carousel-slide.yaml --slide
```

```yaml
# carousel-slide.yaml — paths resolve relative to the config file
kind: slide                      # alternative to the --slide CLI flag
slides_dir: ./slide-media        # 01.png / 01.jpg → still PNG; 01.mp4 / 01.mov → MP4
music: ./track.mp3               # OPTIONAL (only used when the media is a video)
duration: 5                      # for video media; ignored for a still image
ratio: portrait                  # portrait|4:5 (default) | square|1:1 | vertical|9:16|story|reel
total_slides: 6                  # total pages → page-counter pill
brand:
  name: "BinaryFeed"             # wordmark + footer text
slide:
  category: "AI NEWS"            # gradient kicker (optional)
  heading: "Google Earth launches flight simulator"
  page_index: 2                  # this slide's number for the "2 / 6" pill
  fit: contain                   # contain (default) | crop | blur
  body:                          # 1-2 sentences: array, OR one string with blank-line breaks
    - "Explore any location in stunning 3D. No cockpit. No limits."
```

A slide needs **at least one** of `heading` or `body`.

### Reels (`make_reel.py`) — one slide as a 9:16 video

A **reel** is a single slide exported as a standalone Instagram Reel, rendered
through the dedicated **`carousel-reel`** template (a 9:16 safe-area layout).
Top → bottom: **BinaryFeed lockup** (top-left) → **category + title + subtitle**
→ **media card centered in the vertical middle**. It reserves the bottom ~23% for
Instagram's own username/caption/Follow overlay (so our copy is never covered) and
drops the footer + page pill (they'd land in IG's UI zone). The media card is a
fixed height (~42%) so a landscape clip shows with bounded blur filler. The copy is
also meant to be **lighter** — a tight hook + one short line (see `generate_reel()`
in `scripts/pipeline/caption.py`).

Driven by `scripts/make_reel.py` (not `make_carousel.py`). The output is **always a
video** (a reel must be a video):

| Input media | Output |
|-------------|--------|
| Video (`.mp4/.mov/.webm`) | fast ffmpeg composite — clip plays in the card, frozen branding on top |
| Image (`.png/.jpg/.webp`) | the still slide, looped into an N-second MP4 (silent track if no music) |

**Duration:** unlike a carousel slide (capped at 30s), a reel can run the **full
length of its clip** — omit `duration` to use the clip's own length, or set it
explicitly (2s–15min). This is how a full-length video exports even when the
carousel only shows a 30s slide.

**SEO caption:** every reel render also generates an SEO-optimized Instagram
caption (the reel's **description**) and writes it next to the video as
`<stem>.caption.md` (e.g. `reel_2_foo.mp4` → `reel_2_foo.caption.md`). It's a
single-story caption tuned for how Instagram search works: searchable first line
with the named entity, keyword-rich body, a save/share prompt, a `@binaryfeed`
follow CTA, and tiered hashtags including `#Reels`. Generated by
`caption.generate_reel_caption()`; pass `--no-caption` to skip it.

In the dashboard **Produce** page, video slides show a **🎬 Export to reel** button
(image slides don't — reels are video). It opens a panel to edit the reel heading/body
(with ✨ AI prefill for lighter reel copy), pick a length, and render into
`<batch>/reels/reel_<n>_<slug>.mp4`. Exported reels appear as their own gallery items,
and the SEO caption appears in an editable box with a **📋 Copy** button, ready to
paste as the reel's description.

**Usage:**
```bash
# from a video slide's source media (full clip length)
.venv/bin/python scripts/make_reel.py \
  --media output/batch/2026-.../media/s2_clip.mp4 \
  --title "Any topic → a documentary" \
  --body  "Higgsfield turns any subject into a 10-minute explainer video." \
  --category TOOLS \
  --output output/batch/2026-.../reels/reel_2_higgsfield.mp4
```

```yaml
# reel.yaml — paths resolve relative to the config file
media: ./media/s2_clip.mp4       # image OR video (video → clip plays; image → looped)
title: "Any topic → a documentary"   # reel heading (the hero line)
body: "Higgsfield turns any subject into a 10-minute explainer video."  # one short line
category: TOOLS                  # gradient kicker (optional)
ratio: vertical                  # vertical|9:16|story|reel (default). Any RATIO works.
fit: auto                        # crop | blur | auto (default auto)
duration: 8                      # OPTIONAL — omit for the clip's full length (video) / 6s (image)
music: ./bed.mp3                 # OPTIONAL music bed (replaces the clip's own audio)
output: ./reels/reel_2.mp4
brand:
  name: BinaryFeed
```
```bash
.venv/bin/python scripts/make_reel.py --config reel.yaml
```

---

## `carousel-screenshot`

BinaryFeed slide that presents a **provided screenshot as-is** — a tweet, a Reddit post, an article — framed in the rounded card. Same layout as `carousel-slide`; the screenshot is the hero, shown **whole** (`object-fit: contain`) so nothing is cropped. The text block (category + headline + support) is **optional** — with none, the screenshot fills the frame. Driven by `scripts/make_carousel.py` with `--screenshot` (or `kind: screenshot` in YAML).

**The screenshot is always frozen.** Motion depends only on the media:

| Input media (`slides_dir/01.*`) | Output |
|---------------------------------|--------|
| Image (`.png/.jpg`) | `cover.png` — a still image, no audio |
| Video (`.mp4/.mov`) | `cover.mp4` — clip plays inside the card, overlays frozen, music optional |

**Layout:** header · screenshot card (centered, whole) · optional category/headline/support · footer + page pill.

**Usage:**
```bash
.venv/bin/python scripts/make_carousel.py --config examples/carousel-screenshot.yaml --screenshot
```

```yaml
# carousel-screenshot.yaml — paths resolve relative to the config file
kind: screenshot                 # alternative to the --screenshot CLI flag
slides_dir: ./screenshot-media   # 01.png/.jpg → still PNG; 01.mp4/.mov → MP4
music: ./track.mp3               # OPTIONAL (only used when the media is a video)
duration: 5                      # for video media; ignored for a still image
ratio: portrait                  # portrait|4:5 (default) | square|1:1 | vertical|9:16|story|reel
total_slides: 6
brand:
  name: "BinaryFeed"
screenshot:                      # all fields optional — omit the block to show the screenshot bare
  category: "REDDIT DISCUSSION"
  heading: "Reddit compares Fable 5 to Opus 4.8"
  body: "Real user experiences and honest takes from the community."
  page_index: 1
```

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

```yaml
# simple-fade.yaml — paths resolve relative to the config file
screenshot: ./my-image.png
music: ./track.mp3
duration: 20
template: simple-fade
branding:                        # all optional; defaults from renderer/branding.json
  channel_handle: "@ainewsshorts"
```
```bash
.venv/bin/python scripts/make_simple_video.py --config simple-fade.yaml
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

```yaml
# topic.yaml — make_video auto-drafts the script via Claude
topic: "Anthropic shipped Claude Opus 4.8 with better coding and agentic skills"
screenshot: ./screenshot.png      # local file OR a URL (Playwright captures it)
brand: anthropic                  # key into assets/brands/_registry.json
# --- optional (defaults shown) ---
text: |                           # longer source text for richer drafting
  Full article or announcement text...
template: news-reel               # default is diy-style
voice: af_alloy                   # Kokoro TTS voice
music_mood: neutral               # chill | hype | serious | neutral (picks from assets/music/<mood>/)
duration_target: 35               # seconds
platform: both                    # ig | yt | both
output_dir: ./output/claude-opus  # optional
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

```yaml
# topic.yaml — same schema as news-reel; diy-style is the default template
topic: "Anthropic shipped Claude Opus 4.8 with better coding and agentic skills"
screenshot: ./screenshot.png      # local file OR a URL
brand: anthropic                  # key into assets/brands/_registry.json
# --- optional ---
text: "Longer source text for richer drafting..."
template: diy-style               # default
voice: af_alloy
music_mood: neutral               # chill | hype | serious | neutral
duration_target: 35
platform: both
```

---

## Config field reference

| Field | Used by | Meaning |
|-------|---------|---------|
| `topic` | make_video | One-line topic; Claude drafts the script from it |
| `text` | make_video | Optional longer source text for richer drafting |
| `screenshot` | make_video, make_simple_video | Image **file path or URL** (URL → Playwright capture) |
| `brand` | make_video | Key into `assets/brands/_registry.json` (logo + colors) |
| `slides_dir` | make_carousel | Folder holding `01.png/.jpg/.mp4` (the cover media) |
| `music` | all (required for animated; optional for static) | Audio track path |
| `duration` / `duration_target` | all | Video length in seconds |
| `template` | make_video, make_simple_video | Template name (CLI `--template` overrides) |
| `mode` | make_carousel | `static` = frozen (same as `--static`) |
| `kind` | make_carousel | `slide` = inner carousel slide (`--slide`); `screenshot` = present a screenshot as-is (`--screenshot`); default is the cover |
| `ratio` | make_carousel | Aspect ratio: `portrait`/`4:5` (design default), `square`/`1:1`, `vertical`/`9:16`/`story`/`reel`. CLI `--ratio` overrides |
| `total_slides` | make_carousel | Total pages in the carousel → the `N / total` page pill |
| `category` | make_grouped_carousel | Cover gradient kicker label (`AI NEWS`, `RESEARCH`, …); per-slide via `slides[].category` |
| `cover_video` | make_grouped_carousel | `true` + video cover media → autoplaying `cover.mp4` (frozen overlays, playing media, batch music bed) instead of freezing a frame to `cover.png`. CLI: `--cover-video` |
| `voice` | make_video | Kokoro TTS voice id (default `af_alloy`) |
| `music_mood` | make_video | `chill \| hype \| serious \| neutral` |
| `platform` | make_video | `ig \| yt \| both` |
| `brand.name` | make_carousel | BinaryFeed wordmark + footer text |
| `cover.category` | make_carousel (cover) | Gradient kicker label (default `AI NEWS`) |
| `cover.headline` | make_carousel (cover) | Big uppercase Inter headline (auto-fits) |
| `cover.body` | make_carousel (cover) | Supporting sentence(s) under the headline (replaces the old `hook`) |
| `cover.page_index` | make_carousel (cover) | Page number for the pill (default 1) |
| `cover.fit` | make_carousel (cover) | Media fit: `cover` (default) \| `contain` \| `blur` |
| `slide.category` | make_carousel (slide) | Gradient kicker label (optional; hidden when empty) |
| `slide.heading` | make_carousel (slide) | Big uppercase headline (the hero line) |
| `slide.body` | make_carousel (slide) | Supporting sentence(s) beneath the heading (array, or one string with blank-line breaks) |
| `slide.page_index` | make_carousel (slide) | This slide's page number for the `N / total` pill |
| `slide.fit` | make_carousel (slide) | Media fit: `contain` (default — whole screenshot on black) \| `crop` \| `blur` |
| `branding.channel_handle` | make_simple_video | @handle in lockup/watermark |
| `branding.accent_color` | make_simple_video (tweet-frame) | Glow/accent color (hex) |
| `branding.background` | make_simple_video (tweet-frame) | `aurora-dark \| spotlight \| grain-mesh \| solid-minimal` |
| `branding.font` | make_simple_video (tweet-frame) | Display font (Google Fonts family) |
| `output` / `output_dir` | all | Output directory override |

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
5. **Update this file** with your new template's documentation — and it MUST include a complete, copy-pasteable example YAML config block (every template section above has one).
6. **Create `renderer/templates/<name>/template.yaml`** — the machine-readable registry sidecar (see below).
7. No Python changes needed — the CLI auto-discovers templates from this directory.

---

## Machine-readable registry

Every template folder **must** contain a `template.yaml` sidecar alongside `index.html`. This file is read by `scripts/pipeline/registry.py` (`load_templates()`) and drives the Autopilot TUI's template picker — a template without it is invisible to the pipeline.

### Required fields

| Field | Required | Notes |
|---|---|---|
| `name` | yes (must equal folder name) | defaults to folder name if omitted; rejected if present and mismatched |
| `kind` | yes | `video` or `carousel` |
| `orchestrator` | yes | `make_video.py`, `make_simple_video.py`, or `make_carousel.py` |
| `carousel_kind` | **yes for `carousel` kind** | `cover`, `static`, `slide`, or `screenshot`; omit (or ignored) for `video` |

### Optional fields (all default gracefully)

| Field | Default | Notes |
|---|---|---|
| `ratios` | *(any)* | list of canonical ratio names: `square`, `portrait`, `vertical` |
| `fits.media` | `[image, video, none]` | which media types this template handles; valid values: `image`, `video`, `none` |
| `fits.text_length` | `[short, medium, long]` | which text-length buckets fit; valid values: `short`, `medium`, `long` |
| `fits.best_for` | `""` | one-line description of the ideal use case (shown in the TUI picker) |
| `inputs.needs_media` | `false` | `true` if the orchestrator requires a screenshot / image / video |
| `inputs.needs_tts` | `false` | `true` if the orchestrator requires a Kokoro TTS voiceover |
| `inputs.multi_slide` | `false` | `true` for templates that require multiple slide images (carousel inner slides) |

### Example sidecar

```yaml
# renderer/templates/<name>/template.yaml
name: my-template         # must match the folder name exactly; omitting is fine (defaults to folder name)
kind: video               # "video" | "carousel"
orchestrator: make_video.py   # "make_video.py" | "make_simple_video.py" | "make_carousel.py"
# carousel_kind: cover    # ONLY for carousel templates: "cover" | "static" | "slide" | "screenshot"
ratios: [vertical]        # subset of: square, portrait, vertical  (omit → accepts any)
fits:
  media: [image, none]          # which media types this template handles
  text_length: [medium, long]   # which text-length buckets fit
  best_for: "explainer breakdown with screenshot card and narration"
inputs:
  needs_media: false   # true = a screenshot/image/video is required
  needs_tts: true      # true = Kokoro TTS voiceover is required
  multi_slide: false   # true = multiple slide images required (carousel inner slides)
```

`load_templates()` globs `renderer/templates/*/template.yaml` and returns a list of `Template` dataclass instances. Templates that lack `template.yaml` (or have a malformed one) are silently skipped with a log warning.

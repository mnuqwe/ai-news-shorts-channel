# Video Templates

Available templates for the `make-video`, `make_simple_video`, and `make_carousel` CLIs.
Select via `template: "<name>"` in your config YAML or `--template <name>` on the command line.

### Carousel aspect ratio

All four carousel templates (`carousel-cover`, `carousel-static`, `carousel-slide`,
`carousel-screenshot`) support a configurable aspect ratio via `ratio:` in the config
(or `--ratio` on the CLI). Default is **square**. Keep every slide in one carousel on
the **same** ratio — Instagram requires it.

| `ratio` value | Output | Use |
|---|---|---|
| `square` / `1:1` *(default)* | 1080×1080 | feed carousel |
| `portrait` / `4:5` | 1080×1350 | feed carousel (taller, more reach) |
| `vertical` / `9:16` / `story` / `reel` | 1080×1920 | reels / stories |

```bash
.venv/bin/python scripts/make_carousel.py --config slide.yaml --slide --ratio 9:16
```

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
- **Media** — photo/video, top ~68%, slight broadcast contrast. Shown uncropped (`object-fit: contain`); any letterbox bars are filled with a dimmed, blurred blow-up of the same media (no flat-black margins)
- **Brand badge** — small transparent logo lockup, bottom-right of the media zone (clear of a tweet/article's own avatar + menu). Hidden when no logo image is supplied
- **Carousel arrow** — `›` chevron on the right edge with a gentle nudge loop
- **Kicker rule** — brand name between two hairlines, trailing short token becomes a `[chip]` (e.g. `EVOLVING [AI]`)
- **Headline** — heavy condensed caps (Anton), auto-fit to fill the band edge-to-edge over a dark gradient scrim, slides up line-by-line
- **Hook** — "SWIPE FOR MORE" with a breathing pulse

(Instagram draws its own carousel dot indicator, so the template doesn't render one.)

**Usage:**
```bash
.venv/bin/python scripts/make_carousel.py --config examples/carousel.yaml
```

```yaml
# carousel.yaml — paths resolve relative to the config file
slides_dir: ./carousel-slides    # folder with 01.png (cover); 02.. reserved for inner slides
music: ./track.mp3
duration: 8
ratio: square                    # square|1:1 | portrait|4:5 | vertical|9:16|story|reel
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

The frozen sibling of `carousel-cover` — identical layout (media, badge, kicker chyron, condensed headline, swipe hook) with **no animation**. Same `scripts/make_carousel.py` orchestrator with `--static` (or `mode: static` in YAML).

**Smart input detection (cover media = `slides_dir/01.*`):**

| Input media | Output |
|-------------|--------|
| Image (`.png/.jpg`) | `cover.png` — a still 1080×1080 image, no audio |
| Video (`.mp4/.mov`) | `cover.mp4` — video plays underneath, all overlays frozen, music optional |

**Usage:**
```bash
# static still from an image
.venv/bin/python scripts/make_carousel.py --config examples/carousel.yaml --static
```

```yaml
# carousel.yaml (same schema as carousel-cover) — paths relative to this file
slides_dir: ./carousel-slides    # 01.png / 01.jpg → still PNG; 01.mp4 / 01.mov → MP4
music: ./track.mp3               # OPTIONAL in static mode (only used for video media)
duration: 5                      # for video media; ignored for a still image
mode: static                     # alternative to the --static CLI flag
ratio: square                    # square|1:1 | portrait|4:5 | vertical|9:16|story|reel
brand:
  name: "EVOLVING AI"            # trailing short token → [chip]
  accent_color: "#2e7d5b"
  logo: ./logo.png               # optional circular badge; omitted → wordmark
cover:
  headline: "THIS 22-YEAR-OLD GRADUATE STUDENT BUILT A PIRATE WEBSITE..."
  hook: "SWIPE FOR MORE"
```

Everything else (brand block, headline auto-fit, `[chip]` kicker) is identical to `carousel-cover`. Music is optional in static mode (only used when the media is a video).

---

## `carousel-slide`

Instagram carousel **inner slide** — the swipeable content pages that follow the cover (the Evolving AI / sci-bot reference style). Inverse layout of the cover: a **brand lockup top-right**, **body copy** in the upper area, and a **rounded media card** filling the lower area. Driven by `scripts/make_carousel.py` with `--slide` (or `kind: slide` in YAML).

**Text is always frozen.** Motion depends only on the media:

| Input media (`slides_dir/01.*`) | Output |
|---------------------------------|--------|
| Image (`.png/.jpg`) | `cover.png` — a still 1080×1080 image, no audio |
| Video (`.mp4/.mov`) | `cover.mp4` — video plays inside the card, all text/branding frozen, music optional |

**Layout zones (top → bottom):**
- **Brand lockup** (top-right) — small transparent logo circle (shown only when a logo image is given) + display name + optional verified seal + `@handle`
- **Heading** — a short, bold display-font lead line (`slide.heading`). Optional; omit it for body-only slides. Hidden automatically when empty.
- **Body copy** — 0–N lighter, slightly-muted sentences (`slide.body`) describing the slide beneath the heading. Heading + body auto-shrink together only if long enough to crowd the media card.
- **Media card** — rounded-corner image/video, fills the remaining space below the text (flex layout — it can never overlap the copy)
- **Fit** (`slide.fit`) — how the media fills the card: `crop` (fill edge-to-edge, cut overflow), `blur` (whole frame sharp over a blurred fill), or `auto` (default — crop near-square clips, blur-fill portrait/landscape). No flat letterbox bars in any mode.

A slide needs **at least one** of `heading` or `body`. The intended shape is a short heading plus 2–3 sentences; a heading alone or body alone is also valid.

(Instagram draws its own carousel dot indicator, so the template doesn't render one.)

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
ratio: square                    # square|1:1 | portrait|4:5 | vertical|9:16|story|reel
brand:
  name: "Evolving AI"            # display name in the top-right lockup
  handle: "@evolving.ai"         # @handle under the name (omit to hide)
  verified: true                 # show the blue verified seal
  accent_color: "#2e7d5b"        # wordmark tint when no logo image is given
  logo: ./logo.png               # optional circular badge; omitted → wordmark
slide:
  heading: "Sci-Hub, reborn"     # short, bold lead line above the body (optional)
  fit: auto                      # crop | blur | auto (default auto — crop near-square, blur-fill the rest)
  body:                          # 2-3 sentences: array of paragraphs, OR one string with blank-line breaks
    - "Her name is Alexandra Elbakyan, and the site is Sci-Hub."
    - "The new AI is called Sci-Bot, and it is still mostly unknown outside academic circles."
```

---

## `carousel-screenshot`

Instagram carousel slide that presents a **provided screenshot as-is** — a tweet, an article, a post — framed and branded (the Evolving AI screenshot-slide style). Same branded canvas + top-right lockup as `carousel-slide`, but the entire content area is the screenshot you supply; the template draws no text of its own. Driven by `scripts/make_carousel.py` with `--screenshot` (or `kind: screenshot` in YAML).

The screenshot is shown **whole** (`object-fit: contain`) — nothing is cropped. A near-square screenshot fills the canvas almost edge-to-edge; a tall tweet/article screenshot is centered with black side margins. Use this when the screenshot itself is the content (vs. `tweet-frame`, the animated single-video "gallery plinth" presentation).

**The screenshot is always frozen.** Motion depends only on the media:

| Input media (`slides_dir/01.*`) | Output |
|---------------------------------|--------|
| Image (`.png/.jpg`) | `cover.png` — a still 1080×1080 image, no audio |
| Video (`.mp4/.mov`) | `cover.mp4` — clip plays inside the card, lockup frozen, music optional |

**Layout zones:**
- **Brand lockup** (top-right) — circular logo (or wordmark) + display name + optional verified seal + `@handle`
- **Screenshot card** — the provided image/video, rounded corners, centered in the area below the lockup

(Instagram draws its own carousel dot indicator, so the template doesn't render one.)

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
ratio: square                    # square|1:1 | portrait|4:5 | vertical|9:16|story|reel
brand:
  name: "Evolving AI"            # display name in the top-right lockup
  handle: "@evolving.ai"         # @handle under the name (omit to hide)
  verified: true                 # show the blue verified seal
  accent_color: "#2e7d5b"        # wordmark tint when no logo image is given
  logo: ./logo.png               # optional circular badge; omitted → wordmark
# No content block — the screenshot (01.*) carries all the text/imagery itself.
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
| `ratio` | make_carousel | Aspect ratio: `square`/`1:1` (default), `portrait`/`4:5`, `vertical`/`9:16`/`story`/`reel`. CLI `--ratio` overrides |
| `voice` | make_video | Kokoro TTS voice id (default `af_alloy`) |
| `music_mood` | make_video | `chill \| hype \| serious \| neutral` |
| `platform` | make_video | `ig \| yt \| both` |
| `brand.name` | make_carousel | Cover/static: kicker text (trailing ≤3-char token → `[chip]`). Slide: lockup display name |
| `brand.accent_color` | make_carousel | Arrow / chip color (cover); wordmark tint (slide) |
| `brand.logo` | make_carousel | Optional circular badge / logo image |
| `brand.handle` | make_carousel (slide) | `@handle` shown under the name in the lockup |
| `brand.verified` | make_carousel (slide) | Show the blue verified seal next to the name |
| `cover.headline` | make_carousel (cover) | Big condensed headline (auto-fits) |
| `cover.hook` | make_carousel (cover) | Bottom hook text |
| `slide.heading` | make_carousel (slide) | Short bold lead line above the body (optional; hidden when empty) |
| `slide.body` | make_carousel (slide) | Supporting sentences beneath the heading (array, or one string with blank-line breaks) |
| `slide.fit` | make_carousel (slide) | Media fit: `crop` \| `blur` \| `auto` (default auto — crop near-square, blur-fill the rest) |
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

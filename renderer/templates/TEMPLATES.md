# Video Templates

Available templates for the `make-video` and `make_simple_video` CLIs.
Select via `template: "<name>"` in your config YAML or `--template <name>` on the command line.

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

**Usage:**
```bash
.venv/bin/python scripts/make_simple_video.py \
    --screenshot ./my-image.png \
    --music ./track.mp3 \
    --duration 20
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

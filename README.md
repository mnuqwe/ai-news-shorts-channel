# ai-news-shorts-channel

Personal pipeline for an AI-news short-form content channel (IG Reels + YT Shorts + carousels).
Manual posting, fully cost-optimized, 6 layers.

> Architecture and design docs live in `docs/` within this repo.
> This repo is **everything**: code, configs, drafts, posts, AND the design docs that informed them.

## Architecture in 5 bullets

1. **Ingest** ~30 AI-news sources (X handles via RSSHub, arXiv RSS, Reddit `.rss`, HF Daily Papers, newsletters, YouTube channels) into `data/raw/<date>.jsonl`.
2. **Filter & Rank** the firehose down to 1–3 publish-worthy items/day: `scripts/prefilter.py` does deterministic hard filters + dedup → `data/filtered/<date>.json`, then the `/rank-today` Claude Code slash command scores survivors → `data/ranked/<date>.json` (your subscription, $0 marginal).
3. **Draft** voiceover, commentary, on-screen text, captions, and hashtags via the `/draft-top-3` Claude Code slash command, which reads `data/ranked/<date>.json`, applies [`voice/voice.md`](voice/voice.md) + few-shot examples, runs a 5-check judge gate, and writes one `script.json` per item to `posts/<date>/<slug>/`.
4. **Assemble** the video locally with **HyperFrames** (HTML + GSAP, headless-Chrome render) + Kokoro TTS + faster-whisper captions + ffmpeg music mix. `scripts/render_post.py` drives the full Layer-3 → MP4 path; the standalone `make-*` CLIs (below) produce videos and carousels from a single YAML.
5. **Post manually** to IG Reels + YT Shorts. Track analytics weekly. Feedback loop into voice doc + ranker prompt.

## Media generation (the standalone CLIs)

Beyond the full ingest→rank→draft pipeline, three CLIs turn a topic or a screenshot into publish-ready media from one YAML config. All render at **1080×1920** (videos) or **1080×1080** (carousels) via HyperFrames.

| CLI | Input | Output | Auto-draft? | TTS? |
|-----|-------|--------|-------------|------|
| `scripts/make_video.py` | topic + screenshot + brand | 9:16 narrated short | Yes (Claude) | Yes (Kokoro) |
| `scripts/make_simple_video.py` | screenshot + music | 9:16 framed video | No | No |
| `scripts/make_carousel.py` | cover/slide media + brand | 1:1 IG carousel image/video | No | No |
| `scripts/make_grouped_carousel.py` | N media + titles + theme | multi-slide carousel (themed cover + one slide per clip) | No | No |

```bash
# Full narrated short (auto-drafts script via Claude, TTS, captions, render)
./make-video --config examples/gemma-skills.yaml          # wrapper for make_video.py

# Screenshot framed as a gallery exhibit + music (no AI)
.venv/bin/python scripts/make_simple_video.py --config examples/tweet-frame.yaml

# Instagram carousel cover (animated 1080×1080)
.venv/bin/python scripts/make_carousel.py --config examples/carousel.yaml

# Themed multi-slide carousel from several clips/images — one cover + a slide
# per item (title above, media below, branded). Each video slide is composited
# with ffmpeg (fast), not re-rendered frame-by-frame.
.venv/bin/python scripts/make_grouped_carousel.py \
    --title "Awesome Things People Built With Claude Fable" \
    --media a.mp4 b.mp4 c.mp4 \
    --slide-titles "Minecraft from scratch" "Tetris × Racing" "3D in Blender"
# …or drive it from one YAML manifest: --config group.yaml
```

A **visual gallery of all templates** (real renders, hover-to-play for the
motion ones) lives at [`docs/template-gallery.html`](docs/template-gallery.html) —
open it in a browser (`open docs/template-gallery.html`, or serve the repo root
so the sample media and videos load).

**8 templates** ship today — see [`renderer/templates/TEMPLATES.md`](renderer/templates/TEMPLATES.md) for each one's look, inputs, and a copy-pasteable YAML block:

- **9:16 video:** `diy-style` (default — premium dark, additive sections), `news-reel` (full-card scene swaps), `tweet-frame` (screenshot on a glowing plinth), `simple-fade` (Ken Burns + fades)
- **1:1 carousel:** `carousel-cover` (animated first slide), `carousel-static` (frozen cover), `carousel-slide` (inner content page), `carousel-screenshot` (present a screenshot as-is)

Templates are auto-discovered from `renderer/templates/<name>/index.html` — adding one needs no Python changes. Data is injected into each template's `<script id="post-data">` block at render time.

## Which script do I run? (decision guide)

There are three classes of entry point. Pick by **how much you want automated** and **what you're starting from**.

| I want to… | Run | Notes |
|---|---|---|
| **Discover + produce a batch hands-free** (top AI news → mix of videos + carousels) | `scripts/run_batch.py` | Headless. Scrapes subs, ranks, and renders the top *N*, alternating 9:16 video and 1:1 carousel. |
| **Same, but interactively** (review candidates, group, pick template per item) | `scripts/autopilot.py` | The TUI. Best when you want to curate before producing. |
| **Inspect the ranked candidate pool only** (no rendering) | `scripts/run_discovery.py` | Prints the niche-filtered, ranked list + which posts need manual media download. |
| **Produce carousels from specific Reddit URLs** | `scripts/build_carousels.py` | Enrich + render `carousel-static` for each URL you pass. |
| **Make ONE video from a topic + screenshot** | `scripts/make_video.py` | Auto-drafts the script (Claude), TTS, captions, renders 9:16. |
| **Make ONE video from a screenshot + music** (no AI) | `scripts/make_simple_video.py` | `simple-fade` / `tweet-frame`. |
| **Make ONE carousel from media you already have** | `scripts/make_carousel.py` | Cover/slide/screenshot/static kinds. |
| **Make a multi-slide roundup carousel** from several clips/images | `scripts/make_grouped_carousel.py` | Themed cover + one slide per item; video slides composited with ffmpeg. |
| **Run the classic batch pipeline** (ingest → prefilter → `/rank-today` → `/draft-top-3` → `render_post.py`) | `scripts/ingest.sh` then the slash commands | The original 6-layer flow; see "How to run today's ingest". |

**Rule of thumb:** start from a *topic or feed* → `run_batch.py` (hands-free) or `autopilot.py` (curated). Start from a *single asset you already have* → the matching `make_*` CLI.

### End-to-end pipeline walkthrough

The most common workflow is: discover what's trending → pick the top stories → produce a mix of videos and image carousels. Here's how each step works:

#### Step 1: Discover today's AI news

```bash
# Scrape 5 subreddits, rank by relevance × engagement, print the pool
.venv/bin/python scripts/run_discovery.py r/LocalLLaMA r/MachineLearning r/artificial r/singularity r/StableDiffusion
```

This gives you a ranked list like:
```
 1. [rel=9.0 score=90.0] [none ] This week in AI: Meta reportedly closing Llama…
 2. [rel=8.0 score=83.0] [none ] Nobel Winner John Jumper to Leave Google DeepMind…
 3. [rel=8.0 score=80.3] [image] GLM 5.2: 98% of max level intelligence…
```

The `[none]` means the Reddit post is text/link (no image or video in the post itself). That's fine — the pipeline screenshots the page and uses that as the visual.

#### Step 2: Produce (pick ONE of these approaches)

**Option A — Fully automated batch (balanced video + carousel):**

```bash
# Discovers top 5, alternates formats: carousel, video, carousel, video, carousel
.venv/bin/python scripts/run_batch.py --top 5

# Custom subreddits and explicit format order
.venv/bin/python scripts/run_batch.py --top 5 \
    --subreddits r/LocalLLaMA,r/singularity \
    --order video,carousel,video,carousel,carousel
```

Each item goes through: fetch page → screenshot → download media → AI draft → render.
Videos get Kokoro TTS + captions. Carousels get a branded 1:1 cover image.
Output lands in `output/autopilot/<id>/`.

**Option B — Interactive TUI (curate before producing):**

```bash
.venv/bin/python scripts/autopilot.py
```

The TUI lets you browse candidates, multi-select, group related posts into roundups,
and pick the template/format per item before rendering.

**Option C — Single carousel from a specific Reddit URL:**

```bash
# One URL → one branded carousel image
.venv/bin/python scripts/build_carousels.py \
    "https://www.reddit.com/r/LocalLLaMA/comments/abc123/some_post/"
```

**Option D — Multi-slide roundup carousel (cover + slides with headings):**

When you have multiple clips/images and want a themed carousel with one slide per item:

```bash
# From CLI flags
.venv/bin/python scripts/make_grouped_carousel.py \
    --title "Top 5 AI Breakthroughs This Week" \
    --media clip1.mp4 clip2.mp4 screenshot3.png \
    --slide-titles "GLM 5.2 drops" "Rust GPU inference" "JEPA world model" \
    --ratio square

# From a YAML manifest (more control — heading + body per slide, fit mode, music)
.venv/bin/python scripts/make_grouped_carousel.py --config roundup.yaml
```

Example `roundup.yaml`:
```yaml
title: "TOP 5 AI NEWS THIS WEEK"
ratio: square
output: output/weekly-roundup
music: ""  # optional music bed
brand:
  name: BinaryFeed
  handle: "@binaryfeed"
  accent_color: "#E91E63"
slides:
  - media: ./clips/glm52.mp4
    title: "GLM 5.2 Drops"
    body: ["98% of max intelligence at half the cost.", "Open weights, Apache 2.0 license."]
    fit: auto           # auto | crop | blur
  - media: ./clips/rust-gpu.png
    title: "Rust on the GPU"
    body: ["Safe GPU inference competitive with vLLM.", "No CUDA required."]
    fit: blur
  - media: ./clips/jumper.png
    title: "Nobel Winner Joins Anthropic"
    body: ["John Jumper leaves DeepMind.", "AlphaFold creator joins safety-focused lab."]
    fit: crop
```

Each slide renders with a bold heading + 2–3 body sentences. Videos are composited
with ffmpeg (fast path); images are frozen. The `fit` field controls how
mismatched-aspect media fills the card: `crop` (zoom to fill, ≤20% loss), `blur`
(show full media with blurred margins), or `auto` (decides for you).

**Option E — Single narrated video from a topic:**

```bash
.venv/bin/python scripts/make_video.py --config topic.yaml
```

```yaml
# topic.yaml
topic: "GLM 5.2 — 98% intelligence at half the cost"
screenshot: ./screenshot.png
brand: google
template: diy-style      # or news-reel
duration_target: 35
```

Auto-drafts (Claude) → TTS (Kokoro) → captions (faster-whisper) → HyperFrames render → mux → `final.mp4`.

#### Step 3: Find your output

All produced files end up in:
- **Batch/TUI:** `output/autopilot/<post-id>/` (one dir per item — contains `cover.png`, `final.mp4`, config YAML, enriched JSON)
- **Grouped carousel:** `output/grouped-carousel/` (or your `--output` path)
- **Single make_video:** `output/<template-name>/` (or your `output_dir` in YAML)

#### Pipeline stages under the hood

```
discover()          Playwright scrapes each subreddit → LLM niche-relevance judge → ranked pool
    ↓
enrich(candidate)   Fetch full post page → screenshot → download media → scrape comments
                    → fetch linked article → Claude AI draft (headline, body, CTA)
    ↓
produce(item)       Write config YAML → run orchestrator subprocess (make_carousel / make_video /
                    make_grouped_carousel) → HyperFrames render (or fast ffmpeg path) → output
```

## Niche-relevance filtering (live discovery)

When the Autopilot TUI scrapes sources, it doesn't just sort by upvotes — it
runs every candidate past an LLM judge that scores it 0–10 against your channel's
niche, **hard-drops** off-topic posts (crypto, drama, non-AI memes), and
re-ranks survivors by a `relevance × engagement` blend so substance beats
shallow virality.

- **Configure the niche by editing prose, not code:** [`channel.yaml`](channel.yaml)
  holds `name`, `audience`, `niche`, `in_scope` / `out_of_scope` lists, and
  `tone_fit`. The judge reads this as its rubric.
- **Kill switch:** set `relevance_filter: false` in `channel.yaml` to restore the
  old engagement-only ordering exactly. Absent/malformed file → filter off.
- **Fails open:** no API key, an LLM error, truncation, or low coverage all
  degrade to "keep everything, neutral score" — discovery never returns empty
  because the judge broke.
- **Cost:** one batched Claude call per discovery run (Anthropic API if
  `ANTHROPIC_API_KEY` is set, else the `claude` CLI). Roughly 15–30s.

## Quickstart — Autopilot TUI

The Autopilot TUI is an interactive terminal interface that drives the full pipeline: scrape → select → rank → produce. Highlights:

- **Niche-relevance filtering** on every scrape (see above) — junk dropped, good stuff surfaced.
- **Paste URLs** on the Start screen (Reddit posts, articles) to pull in specific items alongside subreddit scrapes.
- **One slide per news item.** A standalone post renders as a single cover image — no self-repeating bullet slides. Related posts get bundled into one **roundup carousel** instead: a themed cover plus one slide per news item (e.g. "Top 5 things people built with X").
- **AI thematic grouping.** Discovery auto-clusters related posts into suggested roundups (best-effort, fail-open); press `g` on the Candidates screen to review/cycle groups, or multi-select posts and the theme is inferred on queue. Each confirmed group renders as one roundup carousel via `make_grouped_carousel.py`.
- **Per-item AI setup** suggests the best format/ratio/template for each post. (Solo posts default to one slide; a multi-slide deep-dive is still available as an explicit Setup-screen choice.)

### Prerequisites

| Dependency | Purpose | Install |
|---|---|---|
| Python 3.12+ | Runtime | `brew install python@3.14` (or your preference) |
| Playwright + Chromium | Reddit scraping + screenshots | `pip install playwright && playwright install chromium` |
| yt-dlp | Reddit video downloads | `brew install yt-dlp` (or `pip install yt-dlp`) |
| Node.js 18+ | HyperFrames rendering | `brew install node` |
| HyperFrames | HTML → PNG/MP4 render engine | `cd renderer && npm install` |
| Kokoro TTS | Voiceover (video templates only) | Included in `requirements.txt` |
| faster-whisper | Word-level captions (video) | Included in `requirements.txt` |
| ffmpeg | Audio mixing + video muxing | `brew install ffmpeg` |
| Anthropic API key | AI drafting + template ranking | `export ANTHROPIC_API_KEY=sk-...` |

### Setup

```bash
# 1. Create venv and install Python deps
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 2. Install Playwright's bundled Chromium
.venv/bin/playwright install chromium

# 3. Install HyperFrames renderer
cd renderer && npm install && cd ..

# 4. (Optional) Set API key for AI ranking/drafting
export ANTHROPIC_API_KEY="sk-ant-..."
# Without this, template ranking falls back to a rule-of-thumb scorer (still works).
```

### Running

```bash
# Real pipeline (live Reddit scrape + render)
.venv/bin/python scripts/autopilot.py

# Demo mode (fake data, no network — tests the UI itself)
.venv/bin/python scripts/autopilot_demo.py
.venv/bin/python scripts/autopilot_demo.py --slow   # with fake delays
```

### TUI Key Bindings

| Screen | Key | Action |
|---|---|---|
| Start | `enter` (in sub input) | Add subreddit to list |
| Start | `enter` (in URL input) | Add a URL (Reddit post / article) as a candidate |
| Start | `-` | Remove highlighted subreddit |
| Start | `enter` / button | Start discovery |
| Candidates | `space` | Toggle select |
| Candidates | `a` | Select all |
| Candidates | `g` | AI thematic grouping (press again to cycle groups) |
| Candidates | `l` | Open post in browser |
| Candidates | `?` | Help popup (explains columns) |
| Candidates | `enter` | Queue selected → Setup |
| Setup | `enter` | Confirm template choice |
| Setup | `s` | Skip this item |
| Setup | `l` | Open post in browser |
| Dashboard | `c` | Cancel current item |
| Dashboard | `l` | Toggle log |
| Results | `o` | Open output file |
| Results | `q` | Quit |

### Troubleshooting

- **macOS Keychain popup** (Chrome Safe Storage): avoided by design. yt-dlp pulls Reddit cookies from **Safari, then Firefox, then none — Chrome is deliberately skipped** because decrypting its cookie store triggers the Keychain prompt (`scripts/fetch_reddit.py`; verify with `scripts/probe_video_cookies.py`). If a video still won't download, log into Reddit in Safari or Firefox.
- **`0C 0V` on all posts**: Playwright/Chromium not installed — run `playwright install chromium`.
- **`make_carousel.py exited 2`**: Usually means no media was downloaded. Check that the post has an image and Playwright can reach it.
- **Template ranking says "rule-of-thumb"**: No `ANTHROPIC_API_KEY` set. Still functional, just uses heuristic scores instead of Claude.

## How to run today's ingest

```bash
./scripts/ingest.sh --tier=all
```

Or in Claude Code: `/ingest-today` (runs the script + summarizes top candidates).

## Project tree

```
.
├── README.md                 # this file
├── decisions.md              # locked-in choices (handle, voice, cadence)
├── make-video                # wrapper → scripts/make_video.py
├── sources.yaml              # declarative source catalog (Layer 1)
├── keywords.yml              # prefilter keyword rules (Layer 2, batch pipeline)
├── channel.yaml              # niche profile + relevance_filter kill switch (live discovery)
├── requirements.txt          # Python deps (kokoro, faster-whisper, playwright, anthropic, …)
├── infra/
│   ├── docker-compose.yml    # RSSHub + Redis (Docker via OrbStack)
│   └── .env.example          # TWITTER_AUTH_TOKEN template (.env gitignored)
├── scripts/
│   ├── ingest.py / ingest.sh # Layer 1 — pull + normalize feeds
│   ├── prefilter.py          # Layer 2 — deterministic hard filter + dedup
│   ├── auto_draft.py         # Claude tool-use drafting (make_video.py)
│   ├── render_helpers.py     # shared TTS/captions/mix/render functions
│   ├── render_post.py        # Layer 4+5 — Layer-3 script.json → final.mp4
│   ├── make_video.py         # CLI: topic + screenshot → narrated short
│   ├── make_simple_video.py  # CLI: screenshot + music → framed video
│   ├── make_carousel.py      # CLI: media + brand → IG carousel
│   ├── make_grouped_carousel.py # CLI: N clips + theme → multi-slide carousel
│   ├── autopilot.py          # interactive TUI over the full pipeline
│   ├── pipeline/             # TUI engine: sources, ranking, relevance, registry, state
│   ├── audio_helpers.py      # music selection + license verification
│   └── post_helpers.py       # slug / path / script validation helpers
├── schemas/                  # JSON Schemas for each layer boundary
├── prompts/                  # make-video-draft.system.md (auto-draft prompt)
├── voice/                    # Layer 3 — voice.md + few-shot examples
├── assets/
│   ├── brands/               # _registry.json + per-brand logo.svg (logo + colors)
│   └── music/                # chill/ hype/ serious/ neutral/ + license.json
├── renderer/
│   ├── branding.json         # channel defaults (handle, colors, fonts)
│   ├── package.json          # hyperframes dependency
│   └── templates/            # 8 HyperFrames templates + TEMPLATES.md
├── examples/                 # ready-to-run YAML configs + sample media
├── data/
│   ├── raw/                  # daily JSONL archives (committed)
│   ├── filtered/ ranked/     # Layer 2 outputs
│   └── source_health.json    # per-source last-success timestamps
├── posts/                    # Layer 3 — script.json per ranked item
├── queue/                    # Layer 4+5 — rendered MP4 + caption.md per post
└── docs/                     # architecture + per-layer specs + operations
    └── claude-commands/      # mirror of slash commands from ~/.claude/commands/
```

## Cost

**$0/month recurring.** Stack:

- Docker engine: OrbStack (free for personal)
- LLM ranking + drafting: Claude Code (your existing subscription, $0 marginal)
- TTS: Kokoro-82M (Apache 2.0, local)
- Captions: faster-whisper (local)
- Video: HyperFrames (HTML + GSAP, headless-Chrome render — local)
- Music: Pixabay (free, commercial use OK)
- Posting: manual

## Status

| Layer | Status |
|---|---|
| Ingestion | ✅ built (`scripts/ingest.py`; live Reddit/URL scrape via the TUI) |
| Filter & Rank | ✅ built (batch: `prefilter.py` + `/rank-today`; live: LLM niche-relevance judge in discovery via `channel.yaml`) |
| Drafting | ✅ built (`/draft-top-3` + `voice/voice.md` + judge gate) |
| Asset Assembly | ✅ built (HyperFrames + Kokoro + faster-whisper; 8 templates; grouped multi-slide carousels) |
| Music & Audio | ✅ built (mood library + ffmpeg loudnorm + sidechain duck) |
| Autopilot TUI | ✅ built (`scripts/autopilot.py`; scrape → niche-filter → group → setup → produce) |
| Manual Posting & Feedback | ⏸️ manual (analytics feedback loop later) |

## Reference

- Templates (all 8, with YAML): [`renderer/templates/TEMPLATES.md`](renderer/templates/TEMPLATES.md)
- **Architecture (as-built, authoritative):** [`docs/architecture/AS-BUILT.md`](docs/architecture/AS-BUILT.md) — the live Autopilot TUI pipeline, engine core, render core, and a live-vs-legacy map of every script.
- Architecture (original 2026-06-06 design, superseded): [`docs/architecture/architecture.md`](docs/architecture/architecture.md)
- Brand voice (Layer 3 source of truth): [`voice/voice.md`](voice/voice.md)
- Per-layer specs: [`docs/layers/`](docs/layers/)
- Build plan: [`docs/operations/build-plan-by-layer.md`](docs/operations/build-plan-by-layer.md)
- Cost analysis: [`docs/operations/cost-optimization.md`](docs/operations/cost-optimization.md)
- Tool decision matrix: [`docs/operations/tool-decision-matrix.md`](docs/operations/tool-decision-matrix.md)
- Legal/policy hardening: [`docs/operations/legal-policy-hardening.md`](docs/operations/legal-policy-hardening.md)
- Original docs README (with reading order): [`docs/architecture-and-layers-README.md`](docs/architecture-and-layers-README.md)

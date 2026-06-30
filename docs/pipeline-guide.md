# Pipeline Guide — All Scripts & When to Use Them

## Decision guide

| I want to… | Run | Notes |
|---|---|---|
| **Discover + produce hands-free** (reel / carousel / grouped roundup) | `scripts/run_pipeline.py --formats …` | The single entry point. Headless, emits `@@STAGE` markers, powers the dashboard. Scrapes subs (+RSS), ranks (niche or `--theme`), enriches, renders the chosen formats. |
| ↳ just the grouped roundup carousel | `scripts/run_pipeline.py --formats grouped` | (`scripts/run_batch.py` is a thin alias for this.) |
| **Same, but interactively** (review candidates, group, pick template per item) | `scripts/autopilot.py` | The TUI. Best when you want to curate before producing. |
| **Inspect the ranked candidate pool only** (no rendering) | `scripts/run_discovery.py` | Prints the niche-filtered, ranked list + which posts need manual media download. |
| **Produce carousels from specific Reddit URLs** | `scripts/build_carousels.py` | Enrich + render `carousel-static` for each URL you pass. |
| **Make ONE video from a topic + screenshot** | `scripts/make_video.py` | Auto-drafts the script (Claude), TTS, captions, renders 9:16. |
| **Make ONE video from a screenshot + music** (no AI) | `scripts/make_simple_video.py` | `simple-fade` / `tweet-frame`. |
| **Make ONE carousel from media you already have** | `scripts/make_carousel.py` | Cover/slide/screenshot/static kinds. |
| **Make a multi-slide roundup carousel** from several clips/images | `scripts/make_grouped_carousel.py` | Themed cover + one slide per item; video slides composited with ffmpeg. |
| **Run the classic batch pipeline** (ingest → prefilter → `/rank-today` → `/draft-top-3` → `render_post.py`) | `scripts/ingest.sh` then the slash commands | The original 6-layer flow. |

## End-to-end pipeline walkthrough

### Step 1: Discover

```bash
# Scrape 5 subreddits, rank by relevance × engagement, print the pool
.venv/bin/python scripts/run_discovery.py r/LocalLLaMA r/MachineLearning r/artificial r/singularity r/StableDiffusion
```

Output:
```
 1. [rel=9.0 score=90.0] [none ] This week in AI: Meta reportedly closing Llama…
 2. [rel=8.0 score=83.0] [none ] Nobel Winner John Jumper to Leave Google DeepMind…
 3. [rel=8.0 score=80.3] [image] GLM 5.2: 98% of max level intelligence…
```

`[none]` = text/link post (no embedded media). The pipeline screenshots the page and uses that.  
`[image]`/`[video]` = has media that gets downloaded and used directly.

### Step 2: Produce

**Option A — Unified pipeline (one command; pick your formats):**

```bash
# Grouped roundup carousel (cover + N slides, no TTS)
.venv/bin/python scripts/run_pipeline.py --formats grouped --top 5
.venv/bin/python scripts/run_pipeline.py --formats grouped --top 5 --title "CUSTOM TITLE"
.venv/bin/python scripts/run_pipeline.py --formats grouped --top 3 --subreddits r/LocalLLaMA,r/singularity

# Work backward from an idea (rank by fit to a theme, which also becomes the cover title)
.venv/bin/python scripts/run_pipeline.py --formats grouped --theme "best new AI tools"

# Other formats — single carousels, 9:16 reels, or several at once
.venv/bin/python scripts/run_pipeline.py --formats carousel --top 3
.venv/bin/python scripts/run_pipeline.py --formats reel,carousel,grouped --top 3
```

Discovers → enriches (screenshot + media download + AI draft) → produces the chosen
formats. `grouped` AI-generates the cover title (unless `--title`/`--theme` given) and
writes `output/batch/<batch-id>/group_config.yaml`; `reel`/`carousel` write one output
per item under `output/autopilot/<id>/`. `scripts/run_batch.py` is a thin alias for
`run_pipeline.py --formats grouped`.

**Option B — Interactive TUI:**

```bash
.venv/bin/python scripts/autopilot.py
```

Browse candidates, multi-select, group related posts, pick template/format per item.

**Option C — Single carousel from a Reddit URL:**

```bash
.venv/bin/python scripts/build_carousels.py "https://www.reddit.com/r/LocalLLaMA/comments/..."
```

**Option D — Multi-slide roundup from local media:**

```bash
.venv/bin/python scripts/make_grouped_carousel.py \
    --title "Top 5 AI Breakthroughs" \
    --media clip1.mp4 clip2.mp4 img3.png \
    --slide-titles "GLM 5.2" "Rust GPU" "JEPA" \
    --ratio square
```

Or from YAML:
```bash
.venv/bin/python scripts/make_grouped_carousel.py --config roundup.yaml
```

Example manifest (the schema `run_pipeline.py --formats grouped` writes and the dashboard edits):
```yaml
title: "TOP 5 AI NEWS THIS WEEK"
category: "AI NEWS"                  # cover gradient kicker (defaults to most common slide category)
hook: "The stories everyone in AI is talking about."   # cover subheading
ratio: portrait
output: output/weekly-roundup
music: ""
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
```

**Option E — Narrated video (uses TTS):**

```bash
.venv/bin/python scripts/make_video.py --config topic.yaml
```

```yaml
topic: "GLM 5.2 — 98% intelligence at half the cost"
screenshot: ./screenshot.png
brand: google
template: diy-style
duration_target: 35
```

Auto-drafts → TTS (Kokoro) → captions (faster-whisper) → HyperFrames render → `final.mp4`.

### Step 3: Find your output

- **Grouped (`--formats grouped`):** `output/batch/<batch-id>/` (cover.png + slide_N.png/mp4 + group_config.yaml)
- **Per-item (`--formats reel,carousel`) + TUI:** `output/autopilot/<post-id>/`
- **Grouped carousel:** `output/grouped-carousel/` (or `--output`)
- **Single make_video:** `output/<template-name>/` (or `output_dir` in YAML)

## Pipeline stages under the hood

```
discover()          Playwright scrapes each subreddit (+RSS) → LLM niche/theme judge → ranked pool
    ↓
enrich(candidate)   Fetch full post page → screenshot → download media → scrape comments
                    → fetch linked article → Claude AI draft (headline, body, CTA)
    ↓
produce()           reel/carousel: write config YAML → orchestrator subprocess → render → output
produce_group()     grouped: write group_config.yaml → make_grouped_carousel.py → roundup
```

A `--theme` makes the relevance judge rank by fit to that one-off topic (and forces the
judge on even when `channel.yaml` has `relevance_filter: false`). `--from-discovery <id>`
skips scrape+rank and resumes from a saved ranked pool.

## Niche-relevance filtering

The relevance judge is configured by `channel.yaml` (niche, in_scope, out_of_scope, tone_fit). It scores every candidate 0–10, drops off-topic posts, and re-ranks by `relevance × engagement`.

- **Kill switch:** `relevance_filter: false` in `channel.yaml`
- **Fails open:** no API key / LLM error → keeps everything
- **Cost:** one Claude call per discovery run (~15–30s)

## Autopilot TUI

Interactive terminal over the full pipeline. Key bindings:

| Screen | Key | Action |
|---|---|---|
| Start | `enter` | Add subreddit / Start discovery |
| Candidates | `space` | Toggle select |
| Candidates | `a` | Select all |
| Candidates | `g` | AI thematic grouping |
| Candidates | `l` | Open in browser |
| Candidates | `enter` | Queue selected → Setup |
| Setup | `enter` | Confirm |
| Setup | `s` | Skip |
| Dashboard | `c` | Cancel |
| Dashboard | `l` | Toggle log |
| Results | `o` | Open output |
| Results | `q` | Quit |

## Troubleshooting

- **macOS Keychain popup**: yt-dlp uses Safari/Firefox cookies (Chrome skipped by design)
- **`0C 0V` on all posts**: run `playwright install chromium`
- **`make_carousel.py exited 2`**: no media downloaded — check post has image/video
- **"rule-of-thumb" ranking**: no `ANTHROPIC_API_KEY` — still works with heuristics

## Classic batch pipeline (legacy)

```bash
./scripts/ingest.sh --tier=all
```

Then use Claude Code slash commands: `/rank-today` → `/draft-top-3` → `render_post.py`.

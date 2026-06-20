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

## Run it

```bash
.venv/bin/python scripts/run_batch.py --top 5
```

That's it. Scrapes Reddit → ranks by relevance → enriches each post (screenshot + downloads videos/images + AI-drafts headline/body) → renders a branded multi-slide carousel (cover + one slide per post). Output lands in `output/batch/<date>/`.

Options:
```bash
--top N              # how many posts (default 5)
--title "..."        # force a cover headline (default: AI-generated from posts)
--subreddits r/X,r/Y # override which subs to scrape
--ratio square       # square | portrait | vertical
```

For the interactive version (browse/curate/group before producing): `.venv/bin/python scripts/autopilot.py`

See [`docs/pipeline-guide.md`](docs/pipeline-guide.md) for all scripts, the full walkthrough, YAML examples, and troubleshooting.

## Setup

```bash
# 1. Create venv and install Python deps
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 2. Install Playwright's bundled Chromium (for Reddit scraping)
.venv/bin/playwright install chromium

# 3. Install HyperFrames renderer
cd renderer && npm install && cd ..
```

Also needed: `brew install ffmpeg yt-dlp` (video downloads + rendering).

The `claude` CLI must be available for AI drafting/ranking (uses your existing Claude Code subscription — $0 marginal). Or set `ANTHROPIC_API_KEY` for direct API access.

## Reference

- [`docs/pipeline-guide.md`](docs/pipeline-guide.md) — all scripts, full walkthrough, YAML examples, troubleshooting
- [`renderer/templates/TEMPLATES.md`](renderer/templates/TEMPLATES.md) — all 8 templates with copy-pasteable YAML
- [`docs/architecture/AS-BUILT.md`](docs/architecture/AS-BUILT.md) — authoritative architecture doc
- [`channel.yaml`](channel.yaml) — niche profile that controls what gets ranked high/dropped

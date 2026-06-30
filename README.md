# ai-news-shorts-channel

Scrapes Reddit, ranks posts by niche-relevance, and renders branded Instagram carousels — one command.

## Run it

```bash
.venv/bin/python scripts/run_pipeline.py --formats grouped --top 5
```

That's it. Scrapes Reddit → ranks by relevance → enriches each post (screenshot + downloads videos/images + AI-drafts headline/body) → renders the output formats you ask for. For `grouped` it builds one branded multi-slide carousel (cover + one slide per post) in `output/batch/<batch-id>/`.

Options:
```bash
--formats LIST       # comma-separated: reel (9:16 video) | carousel (single post) | grouped (one roundup)
--top N              # how many posts (default 3)
--title "..."        # force the grouped cover headline (default: theme, else AI-generated)
--theme "..."        # work backward from an idea — rank the pool by fit to THIS topic
--subreddits r/X,r/Y # override which subs to scrape
--rss                # ALSO pull the X/Twitter + arXiv + HF feed (see below)
--no-reddit          # skip Reddit (use with --rss for an X-only batch)
--ratio portrait     # portrait (4:5, recommended) | square (1:1) | vertical (9:16); reels are always 9:16
--from-discovery ID  # resume a saved Filter+Rank result (skip scrape+rank), e.g. 2026-06-20/224720
--output DIR         # grouped roundup output dir (default output/batch/<batch-id>)
```

`run_pipeline.py` is the **single entry point**. It emits stage-by-stage progress markers and is what the dashboard's Pipeline tab drives — every option above is selectable in the UI. `scripts/run_batch.py` still works as a thin alias for `run_pipeline.py --formats grouped` (kept for cron / muscle-memory).

For the interactive version (browse/curate/group before producing): `.venv/bin/python scripts/autopilot.py`

### Include Twitter/X (and arXiv / Hugging Face)

X handles, arXiv, and HF are catalogued in [`sources.yaml`](sources.yaml) and pulled
via a local **RSSHub** instance into `data/raw/<date>.jsonl`. `run_pipeline.py` reads that
feed with `--rss`; each tweet's page is screenshotted and framed as a carousel slide.

```bash
# 1. Start RSSHub (one-time; needs Docker / OrbStack)
cd infra && docker compose up -d && cd ..

# 2. Refresh the feed (pulls X / arXiv / HF → data/raw/<today>.jsonl)
./scripts/ingest.sh --tier=all

# 3. Run including X
.venv/bin/python scripts/run_pipeline.py --formats grouped --top 5 --rss               # Reddit + X
.venv/bin/python scripts/run_pipeline.py --formats grouped --top 5 --rss --no-reddit   # X-only
```

Edit which X accounts are followed in [`sources.yaml`](sources.yaml) (the `source: x`
rows). Without `--rss`, the run is Reddit-only as before.

### What runs end-to-end

**`scripts/run_pipeline.py`** is the single orchestrator — it drives the whole pipeline and calls into these modules in order:

```
scripts/run_pipeline.py                   ← the one file that runs everything
  │                                          (emits @@STAGE markers; powers the dashboard)
  ├─ scripts/pipeline/sources.py  discover()   scrape subreddits (+RSS) + LLM niche/theme rank
  ├─ scripts/pipeline/engine.py   enrich()      screenshot + download media, then…
  │     └─ scripts/auto_draft.py  draft_from_topic()   AI headline / body / category
  └─ scripts/pipeline/engine.py   produce() / produce_group()
        ├─ reel     → make_video.py        (9:16 narrated video, TTS)
        ├─ carousel → make_carousel.py     (single branded post)
        └─ grouped  → writes output/batch/<batch-id>/group_config.yaml,
                      then make_grouped_carousel.py renders it
              └─ HyperFrames (renderer/templates/carousel-*)
```

So: edit **`run_pipeline.py`** to change the flow; edit the **`renderer/templates/carousel-*`** files to change how slides look.

## Edit the carousel before (or after) rendering

A `grouped` run writes the AI-generated manifest to `output/batch/<batch-id>/group_config.yaml`
and renders it in the same run. To tweak the headlines, body text, categories, slide
order, or which clips are used, **edit that `group_config.yaml`** and re-render just the
carousel (no re-scraping, no AI calls). This is also the file the dashboard's grouped
editor reads, so you can do the same edits from the Produce tab UI:

```bash
# 1. Generate the manifest + first render
.venv/bin/python scripts/run_pipeline.py --formats grouped --top 5

# 2. Edit the manifest — fix a headline, reword body, change a category,
#    reorder slides, drop one, swap a media file, change the cover title…
$EDITOR output/batch/2026-06-20-201340/group_config.yaml

# 3. Re-render from your edited manifest (fast — just compositing)
.venv/bin/python scripts/make_grouped_carousel.py \
    --config output/batch/2026-06-20-201340/group_config.yaml
```

The manifest looks like this — every field is editable:

```yaml
title: "BIG MOVES IN AI THIS WEEK"   # cover headline
category: "AI NEWS"                  # cover gradient label
hook: "The stories everyone in AI is talking about."   # cover subheading
ratio: portrait                      # portrait (4:5) | square | vertical
output: output/batch/2026-06-20-201340
brand:
  name: BinaryFeed
slides:                              # one per post — reorder / delete / add freely
  - media: /abs/path/to/clip.mp4     # the downloaded video/image (or swap your own)
    title: "Google Earth launches flight simulator"   # slide headline
    category: "AI NEWS"              # AI NEWS | AI SERIES | RESEARCH | OPEN SOURCE |
                                     # TOOLS | STARTUP | REDDIT DISCUSSION | PRODUCT LAUNCH
    body:                            # 1-2 supporting sentences
      - "Explore any location in stunning 3D. No cockpit. No limits."
    fit: auto                        # auto | contain | crop | blur (how media fills the card)
```

Slide 1 is always the cover (built from `title` + `category` + `hook`); `slides:` become
pages 2..N. Keep every slide on the same `ratio`.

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

> **Log in to Reddit in Safari.** Reddit video downloads use `yt-dlp --cookies-from-browser safari`, which reuses your **logged-in Reddit session from Safari**. So before running the pipeline, open [reddit.com](https://www.reddit.com) in **Safari** and sign in. Without a logged-in Safari session, gated or higher-quality Reddit videos may fail to download (the pipeline falls back to Firefox cookies, then to no-cookie/Playwright, but Safari is the expected path). Chrome is intentionally **not** used — decrypting its cookie store triggers a macOS "Chrome Safe Storage" Keychain prompt.

## Reference

- [`docs/pipeline-guide.md`](docs/pipeline-guide.md) — all scripts, full walkthrough, YAML examples, troubleshooting
- [`renderer/templates/TEMPLATES.md`](renderer/templates/TEMPLATES.md) — all 8 templates with copy-pasteable YAML
- [`docs/architecture/AS-BUILT.md`](docs/architecture/AS-BUILT.md) — authoritative architecture doc
- [`channel.yaml`](channel.yaml) — niche profile that controls what gets ranked high/dropped

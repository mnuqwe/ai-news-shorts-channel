# ai-news-shorts-channel

Scrapes Reddit, ranks posts by niche-relevance, and renders branded Instagram carousels — one command.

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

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

```bash
# Full narrated short (auto-drafts script via Claude, TTS, captions, render)
./make-video --config examples/gemma-skills.yaml          # wrapper for make_video.py

# Screenshot framed as a gallery exhibit + music (no AI)
.venv/bin/python scripts/make_simple_video.py --config examples/tweet-frame.yaml

# Instagram carousel cover (animated 1080×1080)
.venv/bin/python scripts/make_carousel.py --config examples/carousel.yaml
```

**8 templates** ship today — see [`renderer/templates/TEMPLATES.md`](renderer/templates/TEMPLATES.md) for each one's look, inputs, and a copy-pasteable YAML block:

- **9:16 video:** `diy-style` (default — premium dark, additive sections), `news-reel` (full-card scene swaps), `tweet-frame` (screenshot on a glowing plinth), `simple-fade` (Ken Burns + fades)
- **1:1 carousel:** `carousel-cover` (animated first slide), `carousel-static` (frozen cover), `carousel-slide` (inner content page), `carousel-screenshot` (present a screenshot as-is)

Templates are auto-discovered from `renderer/templates/<name>/index.html` — adding one needs no Python changes. Data is injected into each template's `<script id="post-data">` block at render time.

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
├── keywords.yml              # prefilter keyword rules (Layer 2)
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
| Ingestion | ✅ built (`scripts/ingest.py`) |
| Filter & Rank | ✅ built (`scripts/prefilter.py` + `/rank-today`) |
| Drafting | ✅ built (`/draft-top-3` + `voice/voice.md` + judge gate) |
| Asset Assembly | ✅ built (HyperFrames + Kokoro + faster-whisper; 8 templates) |
| Music & Audio | ✅ built (mood library + ffmpeg loudnorm + sidechain duck) |
| Manual Posting & Feedback | ⏸️ manual (analytics feedback loop later) |

## Reference

- Templates (all 8, with YAML): [`renderer/templates/TEMPLATES.md`](renderer/templates/TEMPLATES.md)
- Architecture: [`docs/architecture/architecture.md`](docs/architecture/architecture.md)
- Brand voice (Layer 3 source of truth): [`voice/voice.md`](voice/voice.md)
- Per-layer specs: [`docs/layers/`](docs/layers/)
- Build plan: [`docs/operations/build-plan-by-layer.md`](docs/operations/build-plan-by-layer.md)
- Cost analysis: [`docs/operations/cost-optimization.md`](docs/operations/cost-optimization.md)
- Tool decision matrix: [`docs/operations/tool-decision-matrix.md`](docs/operations/tool-decision-matrix.md)
- Legal/policy hardening: [`docs/operations/legal-policy-hardening.md`](docs/operations/legal-policy-hardening.md)
- Original docs README (with reading order): [`docs/architecture-and-layers-README.md`](docs/architecture-and-layers-README.md)

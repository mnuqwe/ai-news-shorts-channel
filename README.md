# ai-news-shorts-channel

Personal pipeline for an AI-news short-form content channel (IG Reels + YT Shorts).
Manual posting, fully cost-optimized, 6 layers.

> Architecture and design docs live in `docs/` within this repo.
> This repo is **everything**: code, configs, drafts, posts, AND the design docs that informed them.

## Architecture in 5 bullets

1. **Ingest** ~30 AI-news sources (X handles via RSSHub, arXiv RSS, Reddit `.rss`, HF Daily Papers, newsletters, YouTube channels) into `data/raw/<date>.jsonl`.
2. **Filter & Rank** the firehose down to 1–3 publish-worthy items/day: `scripts/prefilter.py` does deterministic hard filters + dedup → `data/filtered/<date>.json`, then the `/rank-today` Claude Code slash command scores survivors → `data/ranked/<date>.json` (your subscription, $0 marginal).
3. **Draft** voiceover, commentary, on-screen text, captions, and hashtags via the `/draft-top-3` Claude Code slash command, which reads `data/ranked/<date>.json`, applies [`voice/voice.md`](voice/voice.md) + few-shot examples, runs a 5-check judge gate, and writes one `script.json` per item to `posts/<date>/<slug>/`.
4. **Assemble** the video locally with Remotion + Kokoro TTS + faster-whisper captions + ffmpeg music mix.
5. **Post manually** to IG Reels + YT Shorts. Track analytics weekly. Feedback loop into voice doc + ranker prompt.

## How to run today's ingest

```bash
./scripts/ingest.sh --tier=all
```

Or in Claude Code: `/ingest-today` (runs the script + summarizes top candidates).

## Project tree

```
.
├── .gitignore
├── README.md                 # this file
├── decisions.md              # locked-in choices (handle, voice, cadence)
├── infra/
│   ├── docker-compose.yml    # RSSHub + Redis (Docker via OrbStack)
│   ├── .env                  # TWITTER_AUTH_TOKEN (gitignored)
│   └── .env.example          # template
├── sources.yaml              # declarative source catalog
├── scripts/
│   ├── ingest.py             # the pull script (Layer 1)
│   └── ingest.sh             # venv + run wrapper
├── data/
│   ├── raw/                  # daily JSONL archives (committed)
│   └── source_health.json    # per-source last-success timestamps
├── voice/                    # Layer 3 — brand voice + few-shot examples
│   ├── voice.md
│   └── examples/
├── posts/                    # Layers 4-6 — drafts, MP4s, captions per post
└── docs/
    └── claude-commands/      # mirror of slash commands from ~/.claude/commands/
```

## Cost

**$0/month recurring.** Stack:

- Docker engine: OrbStack (free for personal)
- LLM ranking + drafting: Claude Code (your existing subscription, $0 marginal)
- TTS: Kokoro-82M (Apache 2.0, local)
- Captions: faster-whisper (local)
- Video: Remotion (free for personal)
- Music: Pixabay (free, commercial use OK)
- Posting: manual

## Status

| Layer | Status |
|---|---|
| Ingestion | 🚧 building (Step 0–5 in progress) |
| Filter & Rank | 🚧 building |
| Drafting | 🚧 building |
| Asset Assembly | ⏸️ later |
| Music & Audio | ⏸️ later |
| Manual Posting & Feedback | ⏸️ later |

## Reference

- Architecture: [`docs/architecture/architecture.md`](docs/architecture/architecture.md)
- Brand voice (Layer 3 source of truth): [`voice/voice.md`](voice/voice.md)
- Per-layer specs: [`docs/layers/`](docs/layers/)
- Build plan: [`docs/operations/build-plan-by-layer.md`](docs/operations/build-plan-by-layer.md)
- Cost analysis: [`docs/operations/cost-optimization.md`](docs/operations/cost-optimization.md)
- Tool decision matrix: [`docs/operations/tool-decision-matrix.md`](docs/operations/tool-decision-matrix.md)
- Legal/policy hardening: [`docs/operations/legal-policy-hardening.md`](docs/operations/legal-policy-hardening.md)
- Original docs README (with reading order): [`docs/architecture-and-layers-README.md`](docs/architecture-and-layers-README.md)

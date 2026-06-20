# Locked-in decisions

> Update this file when you commit to a choice. Use `git log decisions.md` to see when you changed your mind.

## Channel identity

- **Handle:** _TBD_ — pick a 12-char-or-fewer brand-able handle. Check availability across IG, YT, X, beehiiv.com subdomain, and the matching `.com` / `.so` / `.ai` domain.
- **Niche slice (one corner of AI news to focus on):** _TBD_ — pick ONE: model releases / tool launches / research papers / company news.
- **Voice (one sentence):** _TBD_ — example: "Sober, useful, builder-focused AI-news shorts. Less hype than @rowancheung, more useful than a TLDR clip."
- **Account type:** Business (needed for IG Insights API later)
- **Cadence:** _TBD_ — example: 1/day weekdays, 0 on weekends.

## Workflow constraints

- **Posting:** Manual from phone for v1. Defer auto-posting until follower count > 1K AND time spent posting > 15 min/day.
- **LLM:** Claude Code subscription as primary; Anthropic API as fallback for unattended runs.
- **TTS:** Kokoro-82M (local, free, Apache 2.0). Upgrade to ElevenLabs Pro only if voice cloning becomes a brand priority.
- **Music:** Pixabay free tier with `license.json` audit trail. Upgrade to Uppbeat or Epidemic Sound when channel grows past 1K followers.

## Infrastructure

- **Engine:** OrbStack (Docker engine for Mac, free personal use, lightweight).
- **Hosting:** Local Mac. No VPS until volume forces it.
- **Storage:** Local JSON-Lines (`data/raw/`) committed to git. Notion DB sync deferred to v2.
- **Schedule:** Manual `/ingest-today` slash command at start of morning ritual. `launchd` plist deferred.

## Layer 4 tool — DECIDED: HyperFrames

**Chosen: HyperFrames (HTML + GSAP → headless-Chrome render) + Kokoro-82M TTS + faster-whisper captions + ffmpeg.** Fully local, $0 marginal, composition lives in git as plain HTML.

Rationale: HyperFrames keeps each template as a self-contained `index.html` with a paused GSAP timeline that the renderer seeks frame-by-frame — easier to author/iterate than a Remotion/React project, and (unlike templated-SaaS like Submagic/Creatomate) it sidesteps the YouTube "AI-template" Inauthentic-Content collision. Earlier candidates (HeyGen Hyperframes SaaS, Bannerbear) were rejected for recurring cost / lower control. See [`renderer/templates/TEMPLATES.md`](renderer/templates/TEMPLATES.md), [`docs/architecture/AS-BUILT.md`](docs/architecture/AS-BUILT.md), and `docs/_research/heygen-hyperframes-vs-remotion-2026.md`.

The render core (`scripts/render_helpers.py`) is shared by `render_post.py` and the standalone `make_*.py` CLIs. The original tool-agnostic `script.json` contract still holds (no file paths, no vendor ids; `music_mood`/`suggested_format` are abstract hints), so a future renderer swap stays a localized change.

## Last updated

2026-06-20 — Resolved the Layer-4 UNDECIDED block: **HyperFrames + Kokoro + faster-whisper + ffmpeg** is the as-built render stack. Added [`docs/architecture/AS-BUILT.md`](docs/architecture/AS-BUILT.md) as the authoritative architecture doc and bannered the original design docs as superseded.

2026-06-07 — Layer 3 schemas + scaffolding (script.schema.json, source-meta.schema.json, ranking-meta.schema.json, posts/_TEMPLATE/, scripts/post_helpers.py). Layer 4 tool intentionally deferred.

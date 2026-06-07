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

## Layer 4 tool — UNDECIDED (deliberate)

Layer 4 (asset assembly) tool selection is intentionally deferred. Candidates:

- **Remotion + Kokoro TTS + faster-whisper + ffmpeg** — fully local, $0 marginal, max control. Default mental model for cost reasoning.
- **HeyGen Hyperframes** — paid SaaS avatar pipeline. Lower friction, higher per-video cost.
- **Bannerbear** — paid templated image/video API. Image-first, may not need TTS.
- **Mix** — e.g., Remotion for talking-head, Bannerbear for chart_callout.

To preserve this optionality, the [`schemas/script.schema.json`](schemas/script.schema.json) contract is **tool-agnostic**:

- No file paths in script.json (the one URL field, `screenshot_subject`, is a *subject* — Layer 4 resolves it to a real asset).
- No vendor-specific track ids, voice ids, composition props, or template ids.
- `music_mood`, `suggested_format`, and `b_roll_suggestions[]` are *abstract hints* — every backend can either consume or ignore them.

When Layer 4 is picked, that decision lands here with the rationale.

## Last updated

2026-06-07 — Layer 3 schemas + scaffolding (script.schema.json, source-meta.schema.json, ranking-meta.schema.json, posts/_TEMPLATE/, scripts/post_helpers.py). Layer 4 tool intentionally deferred.

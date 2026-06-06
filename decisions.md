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

## Last updated

2026-06-06 — initial scaffold.

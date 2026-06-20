# AI News Shorts — System Architecture

> ⚠️ **SUPERSEDED DESIGN (2026-06-06) — read [`AS-BUILT.md`](AS-BUILT.md) for what actually runs.**
> This file describes the *original* design: a 6-layer, VPS-hosted, Notion-backed, **n8n + RSSHub + Remotion + ElevenLabs + Telegram + Cloudflare R2** system at ~$11–22/mo. **None of those services have code in this repo.** The build diverged substantially: the as-built system is a **local Textual Autopilot TUI** over **HyperFrames + Kokoro-82M**, scraping Reddit with Playwright, at **$0/mo recurring** — see [`AS-BUILT.md`](AS-BUILT.md). This document is preserved for its **design rationale and the 10 ADRs in §7** (still worth reading — especially ADR-007, mandatory original commentary). For the divergence map, see `AS-BUILT.md` §14.

> Project: ai-news-shorts | Document: architecture/architecture.md | Last updated: 2026-06-06
> Anchor: `/Users/mnuqwe/Desktop/workspace-hub/personal/ai-news-short-form-automation-2026-06-06.md`
> Layer specs: `layers/01-…/06-…`. Operations: `operations/cost-optimization.md`, `tool-decision-matrix.md`, `legal-policy-hardening.md`.

---

## 1. TL;DR

- **What it does:** Pulls AI-news items from 30+ free / native feeds (X via RSSHub, arXiv RSS, Reddit `.rss`, Hugging Face Daily Papers, Substack/Beehiiv newsletters, YouTube channel RSS, HN Algolia), filters and ranks them with a cheap LLM, drafts a short-form script that satisfies YouTube's Inauthentic Content policy, renders a 9:16 MP4 with voiceover + ducked music + open captions, and parks it in a Notion queue with caption drafts. The operator manually posts to Instagram Reels and YouTube Shorts from a phone.
- **Six layers, one VPS, one Mac:** Ingestion → Filter/Rank → Drafting → Asset Assembly → Music/Audio → Manual Posting + Feedback. Layers 1–3 and the audio mixer run on a €5 Hetzner CPX11 VPS; rendering runs on the operator's M-series Mac.
- **Manual posting is a feature, not a placeholder.** It saves $10–39/mo in scheduler subscriptions, sidesteps the IG `instagram_business_content_publish` app-review gate (anchor claim #14) and the YT Data API audit (anchor claim #17), and forces an editorial gate that protects YouTube Partner Program (YPP) eligibility.
- **The binding constraint is YouTube's Inauthentic Content policy** (effective 2025-07-15, anchor claims #8–#11, primary: `support.google.com/youtube/answer/1311392`). Pure "tweet screenshot + music" videos are explicitly YPP-ineligible. Every Short therefore carries ≥10 s of original commentary (voiceover + on-screen "Why this matters" card) plus a single-source-per-Short rule.
- **Cost-optimized end-to-end.** All-free Tier 0 stack runs at ~$5/mo (just the VPS); recommended baseline lands at **~$11–22/mo** all-in: Hetzner CPX11 ($5) + Claude Haiku ranker (~$1.50) + Claude Sonnet 4.5 drafter + Haiku judge with prompt caching ($5–8) + ElevenLabs Starter ($5) + Pixabay music + R2 free tier + Notion + Telegram. Matches the anchor digest "Budget" tier with savings from manual posting.
- **Architecture style:** event-driven over a JSON contract per layer; each layer reads/writes typed records to either Notion or git. Notion is the human surface; **git is the canonical store** for drafts, music license manifest, and Remotion compositions. This dual-store pattern is the lock-in mitigation.
- **Recommended starting tier: "Solid Solo" (~$11–22/mo).** It is the right home for the first six months of solo operation. Frugal Solo ($5/mo) is acceptable for the first 30-day validation window only; Polished Solo ($35–55/mo) is premature spending until 5K+ followers or a sponsorship lands.
- **Non-goals are deliberate.** No live news, no breaking-news < 30-min latency, no original journalism, no mass production, no automated posting in v1. The pipeline ends at "publish-ready asset + caption draft in Notion."

---

## 2. High-level architecture diagram

```
                                   ┌──────────────────────────────────────────────┐
                                   │ EXTERNAL SOURCES (free where possible)       │
                                   │  arXiv RSS (cs.AI / CL / LG / CV)            │
                                   │  Reddit .rss (r/LocalLLaMA, r/ML, ...)       │
                                   │  YouTube channel RSS (feeds/videos.xml)      │
                                   │  HN Algolia API · HF Hub API · HF Daily      │
                                   │  Substack/Beehiiv /feed for newsletters      │
                                   │  X handles via RSSHub /twitter/user/<h>      │
                                   │  Kill-the-Newsletter bridge for TLDR/Rundown │
                                   └────────────────────────┬─────────────────────┘
                                                            │  (HTTPS RSS / Atom / JSON; cron tick every 30 min hot, 2 h warm, 24 h cold)
                                                            ▼
┌───────────────────────────────────────────────────────────────────────────────────────────┐
│ LAYER 01 — INGESTION                                                                       │
│  Hetzner CPX11 VPS (€4.51/mo)                                                              │
│  ┌───────────────────────────────┐    ┌────────────────┐    ┌────────────────┐             │
│  │ RSSHub (Docker) + Redis cache │ →  │ ai-news-ingest │ →  │ Notion DB      │             │
│  │ TWITTER_AUTH_TOKEN env var    │    │ Python script  │    │ items table    │             │
│  └───────────────────────────────┘    │ canon URL +    │    │ + JSON-Lines   │             │
│                                       │ sha256 dedup   │    │ daily archive  │             │
│                                       └────────────────┘    └────────────────┘             │
│  Output schema: {id, source, source_handle, url, title, body, posted_at, raw_payload,      │
│                  status:"raw", tags:[]}                                                    │
└────────────────────────────────────────────────────────┬──────────────────────────────────┘
                                                         │  status="raw" rows polled every 30 min
                                                         ▼
┌───────────────────────────────────────────────────────────────────────────────────────────┐
│ LAYER 02 — FILTER & RANK                                                                   │
│  n8n self-hosted (same VPS) · 4 sequential stages                                          │
│  ┌────────────┐  ┌──────────────┐  ┌────────────────┐  ┌──────────────────────────────┐    │
│  │Stage 1:    │→ │Stage 2:      │→ │Stage 3:        │→ │Stage 4:                      │    │
│  │SQL hard    │  │MiniLM        │  │Claude Haiku    │  │Notion approval queue         │    │
│  │filter      │  │embeddings +  │  │batch-of-20     │  │(Kanban: Today/Kanban/Calendar│    │
│  │(24h, allow-│  │SQLite cosine │  │JSON tool-use   │  │Telegram digest 7:30am        │    │
│  │list, eng.  │  │dedup (0.85   │  │score 1-10 +    │  │status: ready→approved→queued │    │
│  │floors,     │  │drop / 0.75   │  │originality_    │  │                              │    │
│  │keywords)   │  │flag)         │  │angle)          │  │                              │    │
│  └────────────┘  └──────────────┘  └────────────────┘  └──────────────────────────────┘    │
│  Drops 70-80% before LLM. Cost ~$1.50/mo at 200 items/day.                                 │
│  Output: ranked candidate {id, score, suggested_format, originality_angle,                 │
│           recommended_commentary_seed, approved_by, approved_at}                           │
└────────────────────────────────────────────────────────┬──────────────────────────────────┘
                                                         │  status="approved" — the human-in-the-loop gate
                                                         ▼
┌───────────────────────────────────────────────────────────────────────────────────────────┐
│ LAYER 03 — DRAFTING                                                                        │
│  Python `src/drafting/client.py` on the VPS                                                │
│  ┌────────────────────────┐    ┌────────────────────┐    ┌────────────────────────────┐    │
│  │ Claude Sonnet 4.5      │ →  │ Claude Haiku 4.5   │ →  │ git: drafts/YYYY-MM-DD/    │    │
│  │ tool-use emit_draft    │    │ judge: entailment, │    │ {item_id}.json             │    │
│  │ system block: voice.md │    │ originality,       │    │ + optional Notion mirror   │    │
│  │ + 5 few-shot examples  │    │ length, brand-     │    │                            │    │
│  │ (ephemeral cache)      │    │ safety verdict     │    │                            │    │
│  └────────────────────────┘    └────────────────────┘    └────────────────────────────┘    │
│  Hard contract: commentary_line ORIGINAL (anti-paraphrase regex + LLM judge);              │
│  voiceover 50-160 words; caption_ig ≤ 2200 chars; hashtags 10-15.                          │
│  Cost ~$5-10/mo with prompt caching.                                                       │
│  Output: {headline, commentary_line, voiceover_script, on_screen_text[],                   │
│           caption_ig, caption_yt, hashtags[], cta, screenshot_subject_url, music_mood}     │
└────────────────────────────────────────────────────────┬──────────────────────────────────┘
                                                         │  draft.json
                                                         ▼
┌───────────────────────────────────────────────────────────────────────────────────────────┐
│ LAYER 04 — ASSET ASSEMBLY (renders on M-series Mac)                                        │
│  pipeline.py orchestrator → 6 sub-steps:                                                   │
│   1. TTS:         ElevenLabs Starter ($5) primary, Edge TTS free fallback → voiceover.mp3 │
│   2. Captions:    faster-whisper large-v3 word-level → captions.json                       │
│   3. Screenshot:  Playwright Chromium → tweet.png; React <TweetCard> fallback             │
│   4. Render:      `npx remotion render` (React/CSS-in-video, deterministic)                │
│         Composition.tsx beats: hook (0-2s) → screenshot pan/zoom (2-14s) →                 │
│         "Why this matters" 3-bullet commentary card (14-30s) → CTA (30-end)                │
│   5. Audio mix:   ffmpeg loudnorm + sidechaincompress (see Layer 05)                       │
│   6. Thumbnail:   ffmpeg single-frame extract                                              │
│  Output: queue/{date}/{slug}/{final.mp4, thumbnail.jpg, caption.md, metadata.json}         │
└────────────────────────────────────────────────────────┬──────────────────────────────────┘
                                                         │  uses music selection from L05
                                                         ▼
┌───────────────────────────────────────────────────────────────────────────────────────────┐
│ LAYER 05 — MUSIC & AUDIO                                                                   │
│  assets/music/<mood>/ pre-curated 25-30 Pixabay tracks; license.json audit trail           │
│  select_music.py: mood → folder → recent-7-skip → length-filter → random pick              │
│  ffmpeg one-shot:  voiceover (-14 LUFS target) + music (-7 dB pre-attenuated) +            │
│                    sidechaincompress (10 dB duck on voice) +                               │
│                    two-pass loudnorm (I=-14, TP=-1, LRA=11) → final_audio.wav              │
│  audio_manifest.json: track + license URL + measured LUFS + ducking flag                   │
│  Cost: $0 at Tier 0; Uppbeat Premium ($7) or Epidemic Personal ($9-12) at Tier 1.         │
└────────────────────────────────────────────────────────┬──────────────────────────────────┘
                                                         │
                                                         ▼
┌───────────────────────────────────────────────────────────────────────────────────────────┐
│ LAYER 06 — MANUAL POSTING & FEEDBACK                                                       │
│  Notion queue DB (Today / Kanban / Calendar views) ← MP4 link via Cloudflare R2 free       │
│   + Telegram digest 7:30am: top 1-3 posts ranked by score, deep-link to Notion row         │
│   ↓                                                                                         │
│  ╔══════════════════════════════════════════════════════════════════════════════════╗      │
│  ║  HUMAN HANDOFF (5-10 min/day, satisfies YT "meaningful difference" editorial gate) ║    │
│  ║  1. Read caption + commentary script. Tweak first line if jargon-heavy.            ║    │
│  ║  2. Long-press IG video → Save to Photos → IG Reel upload + paste caption.        ║    │
│  ║  3. Long-press YT video → Save to Photos → YT Short upload + paste title/desc.    ║    │
│  ║  4. Paste IG/YT URLs into Notion row → flip Status to "posted".                   ║    │
│  ╚══════════════════════════════════════════════════════════════════════════════════╝      │
│   ↓                                                                                         │
│  Weekly cron (Sun 8am): pull IG Insights + YT Analytics CSV (T0) → Notion analytics DB     │
│  Sun 9am: feedback_loop.py → top-quartile rows → few_shot_top.json → fed back into         │
│           Layer 03 system prompt next week. Bottom-quartile → topic_downweights.json →     │
│           Layer 02 ranker prior. CTA tracking via dub.co bio link → GA4 newsletter funnel. │
└────────────────────────────────────────────────────────┬──────────────────────────────────┘
                                                         │
                                                         ▼
                                       ┌──────────────────────────────────┐
                                       │ Beehiiv newsletter (monetization │
                                       │ vehicle per anchor §6.1):        │
                                       │  ads · paid education ·          │
                                       │  job board · sponsored content   │
                                       └──────────────────────────────────┘
```

Two abstractions are load-bearing:

1. `fetchTweetsByHandle(handle)` in the ingestion layer: three implementations (`rsshub`, `apify`, `xapi`) selected by env var. Monthly maintenance is replacing the implementation, never the call site. (Anchor §7.4 risk #2.)
2. `LLM_PROVIDER` env var on the drafter and ranker: same prompts, swap to GPT-4o or Gemini Flash if Anthropic degrades. <1 hour migration.

---

## 3. Layer summary table

| Layer | Purpose | Primary tool | Monthly cost (Solid Solo) | Effort to set up (1-5) |
|---|---|---|---|---|
| 01 — Ingestion | Pull 30+ source feeds into one normalized stream | Self-hosted RSSHub + native RSS + cron + Notion | $5 (VPS shared by L02, L05 mixing) | 3 |
| 02 — Filter & Rank | Reduce 200–1000 items/day to 1–3 publish candidates | Claude Haiku batched + MiniLM local + SQLite + n8n + Notion approval | ~$1.50 | 3 |
| 03 — Drafting | Turn one item into a publish-ready script package | Claude Sonnet 4.5 + Haiku judge + prompt caching + git store | ~$5–10 | 3 |
| 04 — Asset Assembly | Render 9:16 MP4 with voiceover, captions, commentary card | Remotion + ElevenLabs Starter + faster-whisper + Playwright + ffmpeg | $5 (ElevenLabs) | 4 |
| 05 — Music & Audio | Provide cleared music bed and mix to -14 LUFS | Pixabay Music + freesound CC0 + ffmpeg loudnorm/sidechaincompress | $0 | 3 |
| 06 — Manual Posting + Feedback | Hand asset to human; close analytics loop | Notion DB + Telegram bot + Cloudflare R2 + manual post + weekly cron + feedback_loop.py | ~$0–2 | 2 |
| **Stack total** | | | **~$11–22/mo** | |

The €5 VPS is shared infrastructure across L01, L02 orchestration, L03 drafting, and L05 audio mixing. L04 rendering runs on the operator's existing M-series Mac. L06 storage uses Cloudflare R2's 10 GB free tier.

---

## 4. Data flow walkthrough — one OpenAI release tweet

Trace `@OpenAI: "Today we're releasing GPT-5.5..."` posted at 14:00 UTC through every layer.

**T+0 min — RSSHub fetch (Layer 01).**
Cron tick fires `ai-news-ingest --tier=hot`. The script reads `sources.yaml`, hits `http://localhost:1200/twitter/user/OpenAI` (RSSHub Docker container with Twitter auth cookie), parses the Atom feed via `feedparser`. The `<entry>` for the new tweet emerges:

```jsonc
{
  "id": "5bf3ce…",                                 // sha256(canon_url)
  "source": "x",
  "source_handle": "@OpenAI",
  "url": "https://x.com/OpenAI/status/180123456789",
  "title": "Today we're releasing GPT-5.5...",
  "body": "Today we're releasing GPT-5.5 — better at long-context reasoning, available now in the API.",
  "author": "@OpenAI",
  "posted_at": "2026-06-06T14:00:00Z",
  "ingested_at": "2026-06-06T14:14:22Z",
  "raw_payload": "...",
  "status": "raw",
  "tags": []
}
```

The script (a) writes to `/var/lib/ai-news-shorts/items/2026-06-06.jsonl` (forensic mirror), (b) upserts to the Notion `Items` DB (idempotent on `id`).

**T+15 min — n8n filter/rank tick (Layer 02).**
Stage 1 SQL: `posted_at >= now() - interval '24 hours'` ✓; `source_handle = '@OpenAI'` ∈ allowlist ✓; engagement floor (likes ≥ 200 OR reposts ≥ 50) — likes already 12,400 ✓; keyword gate — "release" ✓. Survives.

Stage 2 dedup: MiniLM encodes `body`. Cosine similarity vs. last 7 days of embeddings. Top match is yesterday's "Sam Altman: GPT-5.5 coming" at 0.79 — `near_duplicate` flag set, but doesn't drop. Embedding written to `embedding_index`.

Stage 3 LLM rank: item joins a batch of 18 others; sent to Claude Haiku with the system prompt and rubric. Returns:

```jsonc
{
  "id": "5bf3ce…",
  "score": 9,
  "reason": "Major-lab GA release; clean tweet UI; original-take potential on price/cadence.",
  "suggested_format": "single_screenshot",
  "originality_angle": "OpenAI's third major-version bump in 90 days — cadence is the story, not capability.",
  "recommended_commentary_seed": "Three model bumps in 90 days. Capability ceilings aren't the bottleneck — release cadence is.",
  "near_duplicate_flag": true
}
```

Top 5 items written to Notion approval DB. Telegram digest fires at the next 7:30 a.m.

**T+18 h — operator approval (still Layer 02, async).**
Operator opens Notion on phone, reviews the row, types their own one-line `originality_angle` (paste-detector forces it). Flips status to `approved`.

**T+19 h — drafting (Layer 03).**
Approval-gate worker pulls the row. `src/drafting/client.py` calls Claude Sonnet 4.5 with `system` block (cached: voice.md + 5 few-shot examples + rules) + user message containing `source_text`, `source_handle`, `category=model_release`. Tool-use returns `emit_draft`:

```jsonc
{
  "headline": "GPT-5.5 DROPS",
  "commentary_line": "OpenAI's third big-version bump in 90 days — release cadence is now monthly, not yearly. The capability story is over; the cadence story has begun.",
  "voiceover_script": "OpenAI just released GPT-5.5. Better long-context reasoning, available now in the API. The interesting part isn't the capability — it's the cadence. Three big-version bumps in ninety days. Big labs are no longer shipping yearly. They're shipping monthly. If you're building on top of these models, your roadmap has to assume monthly drift, not yearly.",
  "voiceover_duration_sec": 32,
  "on_screen_text": ["GPT-5.5", "MONTHLY MODEL CADENCE?", "Source: @OpenAI"],
  "caption_ig": "OpenAI shipped GPT-5.5 today. Three big-version bumps in 90 days — the cadence story is now bigger than capability. Full breakdown in tomorrow's newsletter (link in bio). #AI #OpenAI #LLM #GPT5 #MachineLearning #AINews #TechNews #GenerativeAI #AICommunity #Shorts",
  "caption_yt": "GPT-5.5 — the cadence story nobody's covering.\n\nNewsletter: https://...\n\n#Shorts #AI #OpenAI #GPT5",
  "hashtags": ["#AI", "#OpenAI", "#LLM", "#GPT5", "#MachineLearning", "#AINews", "#TechNews", "#GenerativeAI", "#AICommunity", "#Shorts"],
  "cta": "Full breakdown in tomorrow's newsletter — link in bio.",
  "screenshot_subject": "https://x.com/OpenAI/status/180123456789",
  "music_mood": "neutral"
}
```

Haiku judge runs: `entailment_pass=true`, `originality_pass=true` (commentary not paraphrase), `length_pass=true`, `brand_safety_pass=true`. Draft written to `drafts/2026-06-06/5bf3ce.json` (canonical) and pushed to Notion drafts mirror.

**T+19.1 h — asset assembly (Layer 04, on Mac).**
`pipeline.py 5bf3ce` runs:
- TTS: ElevenLabs sends voiceover_script to Aria voice → `voiceover.mp3` (32 s).
- faster-whisper transcribes voiceover.mp3 with `word_timestamps=True` → `captions.json` (90 word-level entries with startMs/endMs).
- Playwright launches headless Chromium, navigates to the tweet permalink, awaits `article[data-testid="tweet"]`, screenshots → `tweet.png` (1080×1350-ish).
- Music selection (Layer 05): `select_music.py("neutral", 32.0)` → picks `assets/music/neutral/ambient_pad_03.mp3` (38 s), license.json lookup confirms Pixabay license, recent-7 cache updated.
- Audio mix (Layer 05): ffmpeg two-pass loudnorm + sidechaincompress → `final_audio.wav` at -14.0 LUFS / -1.0 dBTP.
- Render: `npx remotion render src/index.ts AINewsReel out/raw.mp4 --props=props.json`. M2 Pro renders the 32 s 1080×1920 30 fps composition in ~22 s wall-clock. Composition: hook 0-2 s ("GPT-5.5 DROPS"), screenshot pan-zoom 2-14 s with on-screen "Source: @OpenAI", commentary card 14-30 s with the 3-bullet "Why this matters" treatment, CTA 30-32 s. Captions ride on top throughout.
- ffmpeg muxes raw.mp4 + final_audio.wav → loudness-normalized MP4. Thumbnail extracted at 1.0 s.
- Outputs land in `queue/2026-06-06/5bf3ce/{final.mp4, thumbnail.jpg, caption.md, metadata.json}`.

**T+19.2 h — queue write (Layer 06).**
`enqueue_post()` uploads `final.mp4` to Cloudflare R2 (returns public URL), creates a Notion queue row with:
- IG video file = R2 URL of final.mp4
- YT video file = same URL
- IG caption (from L03)
- YT title = "GPT-5.5 — the cadence story nobody's covering"
- YT description (from L03)
- Music attribution = empty (Pixabay no-attribution-required)
- Commentary type = `elevenlabs`
- Ranker score = 9
- Status = `ready`
- Scheduled date = tomorrow

**T+34 h (next morning 7:30 a.m.) — Telegram digest.**
Operator's phone buzzes:
> AI News Shorts — 3 posts ready for Sat Jun 07
> 1. ai-news-shorts-2026-06-06-openai-gpt55 (score 9.0) — OpenAI shipped GPT-5.5… Open: notion.so/abc123
> ...

**T+35 h — manual post.**
Operator opens row, tweaks first 4 words of caption, long-presses video → Save to Photos → IG Reel upload (paste caption, add first comment with paper link), then YT Short upload (paste title + description). Pastes IG and YT URLs into the row, flips `Status` to `posted`, sets `Posted at` = now.

**T+8 days — feedback loop.**
Sunday 8 a.m. cron pulls IG Insights + YT Analytics. The GPT-5.5 short hit 4,210 IG reach, 87 saves, 41 shares; YT 9,200 impressions, 31% VTR, 18.2 s avg view duration, +4 subs. `feedback_loop.py` computes composite engagement score, labels it `top_quartile`, exports the IG caption + YT title + commentary script into `/opt/ai-news/few_shot_top.json`. Next week's drafter prompt automatically picks up the new few-shot. The drafter starts mimicking the cadence-framing pattern that worked.

Total elapsed wall-clock: ~3 days from raw tweet to first-week analytics back into the system. Total operator touch: ~7 minutes (5 min approval/edit + 2 min posting).

---

## 5. State machine — item lifecycle

```
                   ┌─────────────┐
                   │ external    │
                   │ source      │
                   └──────┬──────┘
                          │ ingest (cron)
                          ▼
                   ┌──────────────┐         24h freshness expired
                   │   raw        │────────────────────────────────► expired (archive)
                   └──────┬───────┘
        Stage 1 hard      │
        filter passes     │
                          ▼
                   ┌──────────────┐         dropped by hard filter
                   │  filtered    │────────────────────────────────► rejected_hard
                   └──────┬───────┘
        Stage 2 dedup     │
        clean / near-dup  │
                          ▼
                   ┌──────────────┐         dropped by dedup
                   │   deduped    │────────────────────────────────► rejected_dup
                   └──────┬───────┘
        Stage 3 LLM       │
        score ≥ 7         │
                          ▼
                   ┌──────────────┐         score < 7
                   │   ranked     │────────────────────────────────► rejected_score
                   └──────┬───────┘
        Op approves       │
        (Notion gate)     │
                          ▼
                   ┌──────────────┐         op rejects
                   │   approved   │────────────────────────────────► rejected_human
                   └──────┬───────┘
                          │  drafted by Sonnet, judged by Haiku
                          ▼
                   ┌──────────────┐         judge fails twice
                   │   drafted    │────────────────────────────────► manual_review
                   └──────┬───────┘
                          │  Asset Assembly renders
                          ▼
                   ┌──────────────┐         render error
                   │  assembled   │────────────────────────────────► render_failed (retry once)
                   └──────┬───────┘
                          │  enqueue to Notion + R2
                          ▼
                   ┌──────────────┐         48 h stale → auto-drop
                   │   queued     │────────────────────────────────► dropped (stale)
                   └──────┬───────┘
                          │  op posts manually
                          ▼
                   ┌──────────────┐         takedown / DMCA
                   │   posted     │────────────────────────────────► taken_down (legal/takedowns/)
                   └──────┬───────┘
                          │  +7 days → analytics pull
                          ▼
                   ┌──────────────┐
                   │  measured    │
                   └──────┬───────┘
        labels:           │
        top_quartile      │
        middle            │
        bottom_quartile   │
                          ▼
                   ┌──────────────┐
                   │  archived    │  (forever; feeds ranker prior + drafter few-shots)
                   └──────────────┘
```

Each transition writes to the canonical `items` table (or its split-out children: `ranked_candidates`, `drafts`, `queue`, `analytics`) and is append-only. Forensic JSON-Lines mirror at `/var/lib/ai-news-shorts/` plus daily `restic` backup to Backblaze B2 free tier ensures replay-from-raw is always possible.

---

## 6. Stack archetypes

Three pre-built stacks drawn from `tool-decision-matrix.md` §2 and `cost-optimization.md` §1. Each picks one option per layer; cost is the incremental SaaS bill on top of the shared €5 VPS.

### A. Frugal — ~$5/mo (validation only)

| Layer | Tool | Note |
|---|---|---|
| Hosting | Hetzner CPX11 VPS | Shared infra |
| Ingestion | Self-hosted RSSHub + native RSS + Kill the Newsletter for TLDR/Rundown | $0 |
| Storage sink | Notion DB free + JSON-Lines mirror | $0 |
| Filter / rank | Gemini 2.5 Flash free tier (1,500 RPD; prompts may train Google's models) | $0 |
| Drafter | Same Gemini Flash free | $0 (tone tuning needs more prompt work) |
| TTS | Microsoft Edge TTS | $0 ("good enough"; unofficial wrapper) |
| Captions | faster-whisper local on Mac | $0 |
| Renderer | Remotion local | $0 personal-use license |
| Music | Pixabay (curated 30 tracks) + freesound CC0 SFX | $0 |
| Mix | ffmpeg loudnorm + sidechaincompress | $0 |
| Queue | Notion + Telegram bot | $0 |
| Posting | Manual phone | $0 |
| Analytics | Manual CSV export | $0 |
| File hosting | Cloudflare R2 free 10 GB | $0 |
| **Total** | | **~$5/mo** |

When to use: first 30 days, validating whether the format resonates. Trade-off: Gemini Flash free tier may use prompts to improve products (UNVERIFIED current 2026 clause), Pixabay catalog overlap can fire ~1/mo false-positive Content ID claim.

### B. Solid — ~$11–22/mo (recommended baseline)

Frugal + swap drafter to Sonnet, ranker to Haiku, add ElevenLabs Starter, add Haiku judge.

| Δ over Frugal | Tool | Cost |
|---|---|---|
| LLM ranker | Claude Haiku 3.5 batched | ~$1.50 |
| Drafter | Claude Sonnet 4.5 + ephemeral cache | ~$5–10 |
| Judge | Claude Haiku 4.5 | <$1 |
| TTS | ElevenLabs Starter (~30K chars) | $5 |
| **Net additional** | | **~$11–17/mo** |

Total ~$16–22/mo. This is the recommended starting tier. Quality of voice + drafter tone justifies the spend; everything else stays free.

### C. Polished — ~$35–55/mo (after 5K followers / first revenue)

Solid + occasional Opus, music upgrade, audio leveling, optional auto-poster.

| Δ over Solid | Tool | Cost |
|---|---|---|
| Drafter "hero" posts | Opus 4.x for ~3 posts/week | +~$4 |
| Judge | Sonnet 4.5 (stricter) | +~$0.50 |
| Music | Epidemic Sound Personal (takedown protection) OR Uppbeat Premium | $9–12 / $7 |
| Audio | Auphonic Premium for batch leveling on hero posts | $11 |
| B-roll | Storyblocks (only if format expands beyond screenshots) | $15 |
| Auto-poster | Buffer Essentials × 2 channels (only if posting time sustains > 30 min/day) | $10 |
| **Net additional** | | **~$25–40/mo** |

Trigger gate: do not spend here until at least one of (a) sustained > 30 min/day manual posting, (b) > 5K followers each on IG and YT, (c) first paid sponsorship.

---

## 7. Architectural decisions (ADRs)

### ADR-001: Self-host RSSHub on a single VPS rather than pay for X API or Apify

- **Decision:** Run RSSHub + Redis in Docker on a Hetzner CPX11 VPS (€4.51/mo). Provide `TWITTER_AUTH_TOKEN`. Isolate the X path behind a `fetchTweetsByHandle()` abstraction.
- **Alternatives considered:** X API v2 Basic ($100/mo, anchor §1.2), Apify per-run scraping ($0.40/1K tweets), Nitter (effectively broken in 2026), public rsshub.app instance (rate-limited).
- **Why chosen:** Saves $95–100/mo. Abstraction means the X path can be swapped to Apify in <1 hour when RSSHub Twitter routes break (anchor §7.4 risk #2 — assume monthly maintenance toil).

### ADR-002: Manual posting in v1, no scheduler

- **Decision:** Pipeline ends at "publish-ready MP4 + caption draft in Notion." Operator hand-posts from phone.
- **Alternatives considered:** Buffer Essentials ($5/channel/mo × 2 = $10), Postiz self-hosted ($0 + ops), Postiz Team SaaS ($39), direct IG Graph + YT Data API.
- **Why chosen:** Saves $10–39/mo. Avoids the IG `instagram_business_content_publish` app review (anchor claim #14) and the YT API audit (anchor claim #17) — both pass/fail gates in week 1. Forces an editorial pause that protects against accidental YT Inauthentic Content YPP demonetization (anchor claims #8–#11).
- **Upgrade trigger:** sustained > 30 min/day or > 5 posts/day. Until then, manual wins.

### ADR-003: Claude Sonnet 4.5 for drafting + Haiku for ranking and judging

- **Decision:** Sonnet handles the brand-voice-sensitive draft step; Haiku handles cheap classification (rank, judge).
- **Alternatives considered:** GPT-4o + Structured Outputs (comparable, second vendor), Gemini 2.5 Pro (cheaper, more verbose tone), local Llama 3.3 70B (free + $3K Mac, materially worse on short-form copy).
- **Why chosen:** Sonnet wins on brevity-per-dollar with prompt caching (90% read discount on the static `voice.md` + few-shot block); Haiku is ~12× cheaper than Sonnet for classification work where quality lift is marginal. Total LLM bill ~$7/mo at 3 posts/day vs ~$30/mo if Sonnet did everything.

### ADR-004: Remotion (programmatic React/CSS-in-video) for rendering, not Submagic / Captions.ai / Creatomate

- **Decision:** Build a custom Remotion `Composition.tsx` (one-time 8–16 hours of effort).
- **Alternatives considered:** Creatomate JSON templates ($41/mo), Submagic AI templates ($23/mo), Captions.ai ($10–25/mo), MoviePy (Python-native, weaker typography).
- **Why chosen:** Three reasons. (1) Recurring cost: $0 vs. $20–60/mo. (2) Lock-in: composition lives in git, not a vendor's Studio editor. (3) Crucially, **the AI-template SaaS path collides directly with the YouTube AI-template rule (anchor claim #10)** — channels built on Submagic-style templates are exactly what the policy targets. Custom composition is the policy-safe path.

### ADR-005: Pixabay Music for the first 90 days, switch to Uppbeat Premium / Epidemic Sound at 1K followers

- **Decision:** Curate 25–30 Pixabay tracks across 5 mood folders; commit `license.json` audit trail to git; selection script hard-fails if a track isn't in the manifest.
- **Alternatives considered:** YT Audio Library (cross-platform license uncertainty), Uppbeat free (mandatory attribution), Epidemic Sound Personal ($9–12/mo from day 1), Free Music Archive (per-track license inconsistency), Suno/Udio Pro (RIAA lawsuit exposure).
- **Why chosen:** Pixabay Content License clears commercial use on YT and IG with no attribution required. Saves $7–12/mo during the unmonetized validation window. Trigger to upgrade is first Content ID false-positive claim OR 1K followers — at that point the cost of a single claim's revenue loss exceeds the monthly subscription.

### ADR-006: Notion as the human surface; git as the canonical store

- **Decision:** Notion holds the items DB, the approval queue, the queue/posting DB, and the analytics DB. Git (`drafts/YYYY-MM-DD/*.json`, `assets/music/license.json`, `voice/voice.md`, Remotion composition source) is the canonical store. Notion is *always* a mirror.
- **Alternatives considered:** Airtable (1K-row free cap, $24/seat paid), Supabase Postgres (no human review UI), GitHub Issues (brutal mobile UX), AppFlowy / NocoDB self-hosted (operational tax > savings).
- **Why chosen:** Notion is the only free option that combines mobile-friendly Kanban + file attachments + a usable API. But Notion's API (file upload via external URL only as of 2026, UNVERIFIED), free-tier ceiling ambiguity (UNVERIFIED row cap), and vendor risk make it unsafe as a sole source of truth. The dual-store pattern means Notion can vanish overnight and the channel keeps shipping from git.

### ADR-007: Mandatory original commentary on every post (≥10 s voiceover + ≥3 commentary bullets + single source per Short)

- **Decision:** The Drafting layer's `emit_draft` tool schema requires `commentary_line` (LLM-judged original), `voiceover_script` (50–160 words), and `on_screen_text` (≥3 entries). The Asset Assembly Composition.tsx embeds a "Why this matters" card with these bullets. Single-tweet-per-Short rule is enforced editorially.
- **Alternatives considered:** Pure tweet-screenshot-with-music (anchor's "user proposed" baseline), 5-tweet compilations (anchor claim #11 prohibits even with permission), face-cam talking-head insert (highest compliance certainty, lowest automation feasibility).
- **Why chosen:** The YouTube Inauthentic Content policy effective 2025-07-15 (anchor claims #8–#11, primary `support.google.com/youtube/answer/1311392`) makes pure screenshot+music YPP-ineligible. The voiceover + on-screen card combo is the cheapest, fully-automatable architecture that satisfies the "meaningful difference" test. This is the binding constraint, not a stylistic preference.

### ADR-008: Cloudflare R2 (free 10 GB, $0 egress) for video file hosting

- **Decision:** Render layer uploads `final.mp4` to R2; queue layer stores R2 public URL as Notion `external` file attachment.
- **Alternatives considered:** Notion native file upload (UNVERIFIED 2026 API support), AWS S3 (egress $0.09/GB), Backblaze B2 (free 10 GB but egress $0.01/GB), Supabase Storage (free 1 GB).
- **Why chosen:** Zero egress fees + 10 GB free + S3-compatible API. At 5–15 MB per MP4 and 90 posts/mo, the free tier covers ~6+ months of operation. If R2 ever goes paid, `aws s3 sync` migration to Backblaze B2 is one command.

### ADR-009: Two-pass ffmpeg loudnorm + sidechaincompress as the audio pipeline; no Auphonic until volume forces it

- **Decision:** Single ffmpeg invocation handles trim, fade, sidechain duck, and EBU R128 two-pass loudness normalization to I=-14 LUFS, TP=-1 dBTP, LRA=11.
- **Alternatives considered:** Auphonic ($11/mo cloud), sox (redundant with ffmpeg), Adobe Audition / DAW (manual, doesn't fit pipeline).
- **Why chosen:** ffmpeg is already a video assembly dependency; adding sox doubles the toolchain. ffmpeg's loudnorm is competitive with Auphonic for spoken-word at <5 posts/day. Auphonic becomes worth $11/mo only at multi-post-per-day batch processing.

### ADR-010: Dual ingestion abstraction — `fetchTweetsByHandle()` with `rsshub | apify | xapi` implementations

- **Decision:** Every X fetch goes through one Python function. Three implementations selected by env var. RSSHub is default; Apify is the burst fallback ($0.40/1K, capped at $20/mo); X API v2 is the never-trigger paid option.
- **Alternatives considered:** Single hard-coded RSSHub call, Nitter (broken), parallel triple-fetch (waste).
- **Why chosen:** RSSHub Twitter routes break ~monthly (anchor §7.4 risk #2). With the abstraction, the X channel survives outages without code changes — just flip the env var. Without it, the whole pipeline starves whenever X tightens anti-scraping defenses.

---

## 8. What this is NOT

Explicit non-goals. These are deliberate constraints, not gaps to be filled.

- **Not live news.** Latency budget is "tweet posted at 14:00 → Short live in IG/YT next morning." Cron tier is 30 min for hot sources, 2 h for warm, daily for cold. If you need < 30-min latency, this is the wrong architecture — you'd need streaming ingestion, an always-on operator, and a paid scheduler.
- **Not breaking-news or hot-take volume.** No competing with @rowancheung or aggregator-class accounts on speed. The format is Rundown-AI-style "5-minute analysis," not first-on-scene reaction.
- **Not original journalism.** No interviews, no off-platform sourcing, no proprietary datasets. Every post is commentary on a publicly-posted source.
- **Not mass production.** 1–3 posts/day at the comfortable upper bound; 0–1/day during validation. Cost ladder explicitly shows that economics worsen above 5 posts/day. The "Polished Solo" tier exists for quality, not throughput.
- **Not multi-channel/multi-account at v1.** One IG handle, one YT channel. Multi-account future is acknowledged in `06-manual-posting-feedback.md` open question #10 but not in MVP scope.
- **Not auto-posting.** Layer 06 is *manual* by user choice (ADR-002). The pipeline does not log into IG or YT. There is no IG Graph API call, no `videos.insert` call, no scheduler cron firing publish.
- **Not a SaaS product.** No multi-tenant, no auth, no UI beyond Notion. Single-operator tool.
- **Not platform-specific cuts beyond aspect.** One MP4 master gets posted to both IG Reels and YT Shorts with platform-appropriate caption variants from the drafter. No separate edits for TikTok / X video / Threads in v1.
- **Not a YouTube long-form channel.** Shorts-only. Long-form would change everything: longer scripts, RPM economics, different compliance surface.
- **Not an analytics product.** Layer 06 pulls IG Insights + YT Analytics weekly, computes a composite engagement score, and feeds top-quartile rows back as drafter few-shots. It does not surface dashboards, alerts, or per-post drill-downs beyond what Notion's table view shows.
- **Not original visual generation.** No Sora/Veo/Pika/Runway B-roll in v1. The visual asset is the tweet screenshot + the commentary card. Stock B-roll from Pexels/Pixabay is a deferred Tier 2 add.
- **Not voice-cloned narration.** ElevenLabs Starter uses off-the-shelf voices. Voice cloning (legal and reputational hazard) is explicitly out of scope (anchor `legal-policy-hardening.md` §9 risk #13).
- **Not a solo build that needs a co-founder.** Every recurring task in the architecture takes ≤ 30 min/week. The 8–16 hour Remotion build is the largest one-time cost, and it pays for itself across all subsequent rendering.

---

*This architecture document is a synthesis layer; ground truth lives in the per-layer files. Re-read this file when the architecture changes; re-read the layer files when implementation changes. Re-verify all UNVERIFIED pricing and policy claims at vendor pages and `support.google.com/youtube/answer/1311392` quarterly per `legal-policy-hardening.md` §10.*

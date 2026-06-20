# Tool Decision Matrix — AI News Shorts (Solo, Cost-Optimized, Manual Posting)

> ⚠️ **The final tool picks diverged from this matrix's "primary" recommendations.** As built: **HyperFrames** (not Remotion), **Kokoro-82M** (not ElevenLabs), **local files** (not Notion), **Reddit/Playwright scrape** (not RSSHub/n8n), and the **`claude` CLI / Claude Code subscription** (not the Anthropic API as primary). Read this matrix as the original decision space; read [`../architecture/AS-BUILT.md`](../architecture/AS-BUILT.md) §14 for the as-built picks.

> Canonical reference. Built from `layers/01–06` plus the 2026-06-06 anchor research report.
> Last updated: 2026-06-06. Re-verify SaaS pricing claims marked **UNVERIFIED** before commit.

> **LLM rows update — Claude Code as LLM.** The Anthropic API rows for ranking (Claude Haiku 3.5) and drafting (Claude Sonnet 4.5) below should be **read as fallback (◯), not primary (✓)** for the personal-project tier. The primary LLM is the user's existing Claude Code subscription, invoked via slash commands at $0 marginal cost. See [`claude-code-as-llm.md`](claude-code-as-llm.md).
>
> **TTS row update — Kokoro replaces ElevenLabs as primary.** Kokoro-82M (Apache 2.0, Jan 2025) is the new primary (✓) for TTS at $0/mo local. ElevenLabs Starter is demoted to fallback / upgrade path (◯). The "ElevenLabs Starter $5/mo" line item is now $0/mo for the recommended baseline; ElevenLabs Pro ($22/mo) is the upgrade only if voice cloning matters. See [`../layers/04-asset-assembly.md`](../layers/04-asset-assembly.md) §TTS comparison table.
>
> **Combined effect on archetype costs:** Frugal Solo → ~**$5/mo** (just VPS), Solid Solo → ~**$6/mo** (down from $11–13), Polished Solo → ~**$20–40/mo** (down from $35–55, assuming voice cloning + premium music license). The single specific recommendation in §5 should be read with LLM = $0 and TTS = $0.

This file gives a 30-second answer to: *"Which tool do I use at each layer, and what does the whole stack cost?"* It collapses ~40K words across six layer docs into one master table, three pre-built archetype stacks, and a single recommended pick.

---

## 1. Master Tool Table

Columns: Layer / Tool / Category / Cost/mo / Self-host? / OSS? / Best for / Effort (1=trivial, 5=hard) / Recommended (✓ primary, ◯ alt, ✗ avoid).

### Layer 01 — Ingestion

| Tool | Category | Cost/mo | Self-host? | OSS? | Best for | Effort | Rec |
|---|---|---|---|---|---|---|---|
| RSSHub (self-hosted, Docker) | Universal feed adapter | $0 + $5 VPS | Yes | Yes (MIT) | One-process ingestion of X, Reddit, blogs, HF, YT, GitHub | 3 | ✓ |
| RSSHub public (rsshub.app) | Universal feed adapter | $0 | No | Yes | Day-1 prototype only | 1 | ◯ |
| Nitter | X-only fallback | $0 self-host | Yes | Yes | Was a fallback; mostly broken in 2026 | 3 | ✗ |
| Apify Twitter scraper | X premium fallback | ~$5–30 burst | No | No | Emergency burst when RSSHub Twitter routes break | 2 | ◯ |
| X API v2 Basic | Official X API | $100 (UNVERIFIED) | No | No | If you ever need write access | 2 | ✗ |
| X API v2 Pro | Official X API | ~$5,000 (UNVERIFIED) | No | No | Out of scope | 2 | ✗ |
| Reddit `.rss` native | Subreddit feeds | $0 | n/a | n/a (public) | All Reddit ingestion | 1 | ✓ |
| arXiv RSS native | Paper feeds | $0 | n/a | n/a | cs.AI, cs.CL, cs.LG, cs.CV | 1 | ✓ |
| YouTube channel RSS | Channel feeds | $0 | n/a | n/a | Latest 15 videos per channel | 1 | ✓ |
| HF Daily Papers (scrape) | Curated papers | $0 | Yes (script) | Yes | Daily AK-curated paper list | 3 | ✓ |
| HF Hub API | Trending models/datasets | $0 | n/a | n/a | Trending models/datasets/spaces | 2 | ✓ |
| Substack/Beehiiv `/feed` | Newsletter archives | $0 | n/a | n/a | Native RSS where exposed | 1 | ✓ |
| Kill the Newsletter | Email→RSS bridge | $0 | Yes | Yes | TLDR AI / Rundown AI inbox parsing | 2 | ◯ |
| Hacker News Algolia API | HN search | $0 | No | No | Front-page filters by AI keyword | 1 | ✓ |
| Product Hunt GraphQL | Launches | $0 free tier | No | No | Daily AI-tagged launches | 3 | ◯ |
| Notion DB (sink) | Storage + review UI | $0 | No | No | Human-readable review surface | 2 | ✓ |
| Supabase Postgres | Storage | $0 free / $25 Pro | Optional | Yes | Tier-1 upgrade past Notion ceiling | 3 | ◯ |
| SQLite on VPS | Storage | $0 | Yes | Yes | Cheapest hot store | 2 | ◯ |
| Airtable | Storage | $0 free / $20+ paid | No | No | 1K row free cap kills it for daily use | 2 | ✗ |
| cron (POSIX) | Scheduler | $0 | Yes | Yes | The boring correct answer | 1 | ✓ |
| n8n self-hosted | Visual flow + scheduler | $0 + VPS | Yes | Yes (fair-code) | Once flow has branches/loops | 3 | ◯ |
| GitHub Actions cron | Scheduler | $0 (2K min/mo) | No | n/a | Best-effort delivery only | 2 | ✗ |
| Make.com schedule | Scheduler | $9–19/mo | No | No | Ops budget burns fast | 1 | ✗ |
| Hetzner CPX11 VPS | Hosting | €4.51 (~$5) | n/a | n/a | RSSHub + Redis + cron + scripts | 2 | ✓ |
| Backblaze B2 (10 GB free) | Off-host backup | $0 | No | No | restic backup target | 2 | ✓ |

### Layer 02 — Filter & Rank

| Tool | Category | Cost/mo | Self-host? | OSS? | Best for | Effort | Rec |
|---|---|---|---|---|---|---|---|
| Claude Haiku 3.5 / 4.5 | LLM ranker | ~$1.50 (200 items/day) | No | No | Cheapest credible JSON ranker | 2 | ✓ |
| Claude Sonnet 4 / 4.5 | LLM ranker | ~$5.50 | No | No | Promote if Haiku misranks | 2 | ◯ |
| GPT-4o-mini | LLM ranker | ~$0.40 | No | No | Already on OpenAI | 2 | ◯ |
| Gemini 2.5 Flash | LLM ranker | ~$0.20 (or free tier) | No | No | Cheapest commercial; free tier | 2 | ◯ |
| Llama 3.2/3.3 via Ollama (local) | LLM ranker | $0 (electricity) | Yes | Yes | If you have a Mac mini at home | 4 | ◯ |
| Groq (Llama 3.3 70B cloud) | LLM ranker | ~$1.30 | No | No | Sub-second latency | 2 | ◯ |
| all-MiniLM-L6-v2 (local) | Embeddings | $0 | Yes | Yes (Apache 2.0) | <10K-vector dedup, CPU-fine | 2 | ✓ |
| bge-small-en-v1.5 (local) | Embeddings | $0 | Yes | Yes | Drop-in upgrade if MiniLM duplicates fire | 2 | ◯ |
| OpenAI text-embedding-3-small | Embeddings | ~$0.02 | No | No | Already on OpenAI | 1 | ◯ |
| Voyage voyage-3-lite | Embeddings | UNVERIFIED | No | No | Marginal retrieval edge | 2 | ✗ |
| SQLite + numpy cosine | Vector store | $0 | Yes | Yes | <10K vectors, simplest possible | 1 | ✓ |
| Chroma (embedded) | Vector store | $0 | Yes | Yes | Python-native upgrade | 2 | ◯ |
| Qdrant (Docker sidecar) | Vector store | $0 + RAM | Yes | Yes | 100K+ vectors, hybrid search | 3 | ✗ |
| pgvector on Supabase | Vector store | $0 free | Optional | Yes | Already need Supabase | 3 | ◯ |
| n8n self-hosted | Orchestration | $0 + VPS | Yes | Yes | Visual debug surface | 3 | ✓ |
| Pipedream | Orchestration | $0 (100K invocations) | No | No | Code-first alternative | 2 | ◯ |
| Make.com Core | Orchestration | $9 → $19+ | No | No | 10K-op cap bites at scale | 1 | ✗ |
| Zapier Professional | Orchestration | $20+ | No | No | Premium tax for personal | 1 | ✗ |
| Notion (approval queue) | Human review surface | $0 | No | No | Mobile-friendly approval UX | 2 | ✓ |
| Airtable (approval queue) | Human review surface | $0 free | No | No | 1K-row cap | 2 | ◯ |
| Telegram bot (approval) | Human review surface | $0 | n/a | n/a | Lowest mobile friction | 2 | ◯ |

### Layer 03 — Drafting

| Tool | Category | Cost/mo | Self-host? | OSS? | Best for | Effort | Rec |
|---|---|---|---|---|---|---|---|
| Claude Sonnet 4.5 + cache | Draft writer | $5–10 (90/mo) | No | No | Best brevity + tone copy | 2 | ✓ |
| Claude Haiku 4.5 | Judge / gate | <$1 | No | No | Entailment + originality check | 2 | ✓ |
| Claude Opus 4.x | Draft writer | $25–50 | No | No | "Hero" posts only | 2 | ◯ |
| GPT-4o + Structured Outputs | Draft writer | $4–8 | No | No | Failover model | 2 | ◯ |
| GPT-4o-mini | Judge alt | $0.30–0.60 | No | No | Cheaper judge than Haiku | 2 | ◯ |
| Gemini 2.5 Pro | Draft writer | $3–6 | No | No | Long-context flex | 2 | ◯ |
| Gemini 2.5 Flash (free tier) | Draft writer | $0 (1,500 RPD) | No | No | Tier-0 validation | 1 | ◯ |
| Local Llama 3.3 70B / Qwen 2.5 72B | Draft writer | $0 + ~$3K Mac | Yes | Yes | After 20 posts/day across channels | 5 | ✗ |
| Git repo (drafts/) | Storage | $0 | Yes | Yes | Canonical, diff-able, versioned | 1 | ✓ |
| Notion (mirror) | Storage mirror | $0 | No | No | Mobile review UX | 2 | ◯ |

### Layer 04 — Asset Assembly (Video)

| Tool | Category | Cost/mo | Self-host? | OSS? | Best for | Effort | Rec |
|---|---|---|---|---|---|---|---|
| Remotion | Programmatic video | $0 personal (UNVERIFIED 2026 license) | Yes | Source-available | Full React/CSS-in-video control | 4 | ✓ |
| Motion Canvas | Programmatic video | $0 | Yes | Yes (MIT) | TS-native if you avoid React | 4 | ◯ |
| MoviePy | Programmatic video | $0 | Yes | Yes | Python-native, weak typography | 3 | ◯ |
| FFmpeg + bash | Programmatic video | $0 | Yes | Yes | Sub-layer; tedious as primary | 5 | ◯ |
| Editly | Programmatic video | $0 | Yes | Yes | Simple cuts only | 2 | ✗ |
| Manim | Programmatic video | $0 | Yes | Yes | Math/chart explainers (wrong domain) | 4 | ✗ |
| Creatomate | JSON-template SaaS | ~$41 (UNVERIFIED) | No | No | Faster setup than Remotion | 2 | ◯ |
| Shotstack | JSON-template SaaS | ~$25+ | No | No | Same family as Creatomate | 2 | ✗ |
| Bannerbear | JSON-template SaaS | $49–99 | No | No | Image-first; weaker for video | 2 | ✗ |
| JSON2Video | JSON-template SaaS | $10–30 | No | No | Cheapest of templated path | 2 | ◯ |
| Submagic | AI-native end-to-end | $15–30 | No | No | Direct collision with YT Inauthentic policy claim #10 | 1 | ✗ |
| Captions.ai | AI-native end-to-end | $10–25 | No | No | Same policy collision | 1 | ✗ |
| InVideo AI | AI-native end-to-end | $20–60 | No | No | Same policy collision | 1 | ✗ |
| Opus Clip | Clip extractor | $20+ | No | No | Wrong shape (long→short) | 1 | ✗ |
| ElevenLabs Starter | TTS | $5 | No | No | Best voice, voice clone on Pro+ | 1 | ✓ |
| Microsoft Edge TTS | TTS | $0 | n/a | Wrapper OSS | Free fallback; "good enough" | 1 | ✓ |
| OpenAI TTS | TTS | $15/1M chars | No | No | Pay-per-use alternative | 1 | ◯ |
| Coqui XTTS | TTS | $0 self-host | Yes | Yes | Open-source voice clone | 4 | ◯ |
| Piper TTS | TTS | $0 | Yes | Yes | Embeddable, lower naturalness | 3 | ◯ |
| faster-whisper (large-v3) | Captions | $0 | Yes | Yes (MIT) | Realtime+ on M-series, word-level timestamps | 3 | ✓ |
| OpenAI Whisper API | Captions | ~$0.006/min | No | No | If no Mac available | 1 | ◯ |
| AssemblyAI | Captions | ~$0.37/hr | No | No | Diarization extras, overkill here | 1 | ✗ |
| Deepgram | Captions | ~$0.0043/min | No | No | Fastest API | 1 | ◯ |
| Playwright (self-host) | Tweet screenshot | $0 | Yes | Yes | Real-screenshot authenticity | 3 | ✓ |
| Self-built React `<TweetCard>` | Tweet screenshot | $0 | Yes | Yes | Bypasses X scrape entirely | 3 | ✓ (fallback) |
| Browserless | Hosted Playwright | $20+ | No | Mostly | Removes infra pain | 1 | ✗ |
| Pexels API | B-roll | $0 | No | No | Free commercial use | 2 | ✓ |
| Pixabay API | B-roll | $0 | No | No | Free commercial use | 2 | ✓ |
| Storyblocks | B-roll | ~$15–30 | No | No | Big library, not needed for screenshots | 2 | ✗ |
| Cloudflare R2 | Output asset hosting | $0 (10 GB free) | No | No | Zero-egress video host | 2 | ✓ |
| iCloud / Dropbox sync | Output sink | $0 (free tiers) | No | No | Mac→phone hand-off | 1 | ✓ |
| Remotion Lambda | Render farm | ~$0.50/render (UNVERIFIED) | No | No | Burst when local Mac is bottleneck | 3 | ◯ |

### Layer 05 — Music & Audio

| Tool | Category | Cost/mo | Self-host? | OSS? | Best for | Effort | Rec |
|---|---|---|---|---|---|---|---|
| Pixabay Music | Royalty-free library | $0 | n/a | n/a | YT+IG commercial cleared, no attribution | 1 | ✓ |
| YouTube Audio Library | Platform-supplied | $0 | n/a | n/a | Cross-platform license uncertain | 2 | ◯ |
| Free Music Archive | CC library | $0 | n/a | Mixed | Per-track license audit required | 4 | ✗ |
| Uppbeat free tier | Royalty-free library | $0 | No | No | Attribution per track = caption toil | 2 | ✗ |
| Uppbeat Premium | Royalty-free library | ~$7 (UNVERIFIED) | No | No | No attribution + Content ID safety key | 2 | ◯ |
| Epidemic Sound Personal | Royalty-free library | ~$9–12 (UNVERIFIED) | No | No | Takedown-protection legal team | 2 | ◯ |
| Artlist | Royalty-free library | $16–30 | No | No | Bigger catalog at 2× the price | 2 | ✗ |
| Soundstripe | Royalty-free library | $16–25 | No | No | No clear edge over Epidemic | 2 | ✗ |
| PremiumBeat / AudioJungle | Pay-per-track | $10–50/track | No | No | Wrong cost model for daily output | 3 | ✗ |
| Suno Pro | AI-generated | $24–30 | No | No | Pending RIAA lawsuit clarity | 3 | ✗ |
| Udio Pro | AI-generated | ~$24 | No | No | Same lawsuit exposure | 3 | ✗ |
| MusicGen (Meta, OSS) | AI-generated, self-host | $0 + GPU | Yes | Yes | Defer until cheap GPU inference | 5 | ✗ |
| freesound.org | SFX (CC0/CC-BY) | $0 | n/a | Mixed | Whoosh / pop / ding library | 2 | ✓ |
| ZapSplat | SFX | $0 free / $5 Gold | No | No | Bigger SFX catalog | 2 | ◯ |
| ffmpeg `loudnorm` + `sidechaincompress` | Audio processing | $0 | Yes | Yes (LGPL/GPL) | EBU R128 -14 LUFS + ducking in one pass | 3 | ✓ |
| Auphonic | Cloud audio processing | $11 (UNVERIFIED) | No | No | Tier-2 batch leveling+denoise | 2 | ◯ |
| sox | OSS audio processing | $0 | Yes | Yes | Redundant with ffmpeg | 3 | ✗ |

### Layer 06 — Manual Posting & Feedback

| Tool | Category | Cost/mo | Self-host? | OSS? | Best for | Effort | Rec |
|---|---|---|---|---|---|---|---|
| Notion (queue + analytics DB) | Queue UX | $0 | No | No | Mobile UX, Kanban, file attach | 2 | ✓ |
| Telegram bot (digest) | Notification | $0 | n/a | n/a | Daily 7:30am push to phone | 2 | ✓ |
| Airtable | Queue UX | $0 → $24+ | No | No | Better UX, worse cost trajectory | 2 | ◯ |
| GitHub Issues + Releases | Queue UX | $0 | No | n/a | Truly free fallback; brutal mobile | 3 | ✗ |
| Local Markdown + Obsidian | Queue UX | $0 | Yes | Mostly | Operator notes, not handoff | 2 | ◯ |
| Google Drive + Sheets | Queue UX | $0 | No | No | Viable if already on Workspace | 2 | ◯ |
| Trello | Queue UX | $0 → $5 | No | No | 10 MB attachment cap on free | 2 | ✗ |
| Slack | Queue UX | $0 | No | No | Companion notification only | 1 | ✗ |
| AppFlowy / Outline / NocoDB | Queue UX (self-host) | ~$5–10 VPS | Yes | Yes | Operational tax > savings | 4 | ✗ |
| Buffer Essentials | Auto-poster | $5/channel/mo (VERIFIED) | No | No | Simplest auto-publish (T2 trigger only) | 1 | ◯ |
| Postiz self-hosted | Auto-poster | $0 + VPS (VERIFIED AGPL-3.0) | Yes | Yes | Free auto-publish if you want T2 | 3 | ◯ |
| Postiz Team SaaS | Auto-poster | $39 (VERIFIED) | No | Yes | RSS auto-posting unlocked | 1 | ✗ |
| Direct IG Graph + YT Data API | Auto-poster | $0 | Yes (your code) | n/a | 10–20h engineering + audit risk | 5 | ✗ |
| Cloudflare R2 (10 GB free) | Video file hosting | $0 | No | No | External-URL host for Notion attach | 2 | ✓ |
| Supabase Storage (1 GB free) | Video file hosting | $0 | Optional | Yes | Smaller free tier | 2 | ◯ |
| Bitly | Bio-link redirector | $0 (10 links/mo) | No | No | Tight free tier | 1 | ✗ |
| dub.co | Bio-link redirector | $0 free / self-host | Optional | Yes | Generous free tier | 2 | ✓ |
| Yourls (self-host) | Bio-link redirector | $0 + VPS | Yes | Yes | Best for cost long-term | 3 | ◯ |
| Google Analytics 4 | Newsletter funnel | $0 | No | No | UTM-tagged signup attribution | 2 | ✓ |

---

## 2. Stack Archetypes

Three pre-built stacks, picked end-to-end so each tool composes with the rest. Cost shown is the **incremental** SaaS bill — VPS (€5) is shared infra and counted once.

### A. Frugal Solo — $5/mo (everything free, one shared VPS)

| Layer | Tool | Note |
|---|---|---|
| Hosting | Hetzner CPX11 VPS | €4.51 (~$5) shared by everything below |
| Ingestion engine | Self-hosted RSSHub + Redis | One Docker compose |
| Sources | Native RSS for arXiv / Reddit / YT / HN; Kill the Newsletter for TLDR + Rundown | $0 |
| Storage | Notion DB (free) + JSON-Lines mirror on disk | $0 |
| Scheduler | cron on the VPS | $0 |
| Filter (hard) | SQLite + Python | $0 |
| Embeddings + dedup | all-MiniLM-L6-v2 (local) + numpy cosine | $0 |
| LLM ranker | Gemini 2.5 Flash free tier (1,500 RPD) | $0 (prompts may be used to improve products) |
| Approval surface | Notion DB Kanban + Telegram bot | $0 |
| Drafter | Gemini 2.5 Flash free tier | $0 |
| Judge / gate | Same model, second prompt | $0 |
| Drafts store | Git repo | $0 |
| TTS | Microsoft Edge TTS | $0 |
| Captions | faster-whisper large-v3 (M-series Mac) | $0 |
| Screenshot | Playwright + React `<TweetCard>` fallback | $0 |
| B-roll | Pexels + Pixabay | $0 |
| Renderer | Remotion local | $0 (personal-use license) |
| Music | Pixabay Music (curated 30 tracks) | $0 |
| SFX | freesound.org CC0 | $0 |
| Audio mixing | ffmpeg `loudnorm` + `sidechaincompress` | $0 |
| File hosting | Cloudflare R2 (10 GB free) | $0 |
| Queue UX | Notion + Telegram digest | $0 |
| Posting | Manual on phone | $0 |
| Analytics | Manual CSV export weekly | $0 |
| Bio-link | dub.co free | $0 |
| **Total** | | **~$5/mo** |

Trade-off: Gemini Flash free tier may use prompts for product improvement; tone may need more prompt tuning than Sonnet. Pixabay overlap can fire false-positive Content ID claims (~7-day dispute resolution).

### B. Solid Solo — $11–13/mo (recommended baseline)

Everything in Frugal, swap these:

| Layer | Tool | Cost |
|---|---|---|
| LLM ranker | Claude Haiku 3.5/4.5 | ~$1.50 |
| Drafter | Claude Sonnet 4.5 + prompt caching | ~$5–8 |
| Judge | Claude Haiku 4.5 | <$1 |
| TTS | ElevenLabs Starter (~30K chars) | $5 |
| Music | Pixabay (still primary) | $0 |
| **Net total** | | **~$11–13/mo** |

This is the sweet spot for the first 6 months of daily posting at ~3 posts/day.

### C. Polished Solo — $35–55/mo (after 5K followers / first revenue)

Solid + these upgrades:

| Layer | Tool | Cost |
|---|---|---|
| Drafter | Sonnet 4.5 daily + Opus 4.x for ~3 hero posts/wk | +~$4 |
| Judge | Sonnet 4.5 (stricter than Haiku) | +~$0.50 |
| Music | Epidemic Sound Personal (takedown legal protection) | $9–12 |
| Audio | Auphonic Premium (batch leveling + denoise for hero posts) | $11 |
| B-roll | Storyblocks (only if format expands) | $15 |
| Auto-poster | Buffer Essentials × 2 channels (only if posting time >30 min/day) | $10 |
| **Net total** | | **~$35–55/mo** |

Trigger gates: do **not** spend here until at least one of [posting time >30 min/day, accounts >5K followers each, first sponsorship paid].

---

## 3. Lock-in / Migration Risk

For every paid tool: how trapped are you if vendor disappears or 5×s the price?

| Tool | Cost/mo | Lock-in severity | Migration path | Time to migrate |
|---|---|---|---|---|
| Hetzner VPS | $5 | Low | Any KVM provider (DO, OVH, Oracle Free) — `restic restore` | 2–4 hours |
| ElevenLabs | $5 | Low | Edge TTS / OpenAI TTS / Coqui XTTS — code is one HTTP node | 1 hour |
| Anthropic API (Sonnet/Haiku) | $5–10 | Low | GPT-4o / Gemini swap behind `LLM_PROVIDER` env var; same prompts work | 1 day (incl. eval) |
| OpenAI API | $4–8 | Low | Anthropic / Gemini swap | 1 day |
| Cloudflare R2 | $0–5 | Low | S3-compatible API — `aws s3 sync` to Backblaze B2 / S3 / Supabase | 4 hours for 10 GB |
| Notion (queue + drafts mirror) | $0 | Medium | Markdown + git is canonical; Notion is mirror only — re-create DB on Airtable / NocoDB | 1–2 days for schema rebuild |
| Buffer Essentials | $10 | Low | Postiz self-hosted; same OAuth flow per channel | 1 day |
| Postiz Team SaaS | $39 | Low (it's the same product self-hosted) | `docker compose up` for self-host | 4–8 hours |
| Epidemic Sound | $9–12 | Medium | Tracks are NOT downloadable for use after subscription ends — **must re-mix old videos with replacement music** if you stop subscribing | Re-render any active monetized video |
| Uppbeat Premium | $7 | Medium | Same constraint as Epidemic — license tied to active sub | Re-render |
| Pixabay Music | $0 | None | License is permanent per download; tracks stay legal forever | n/a |
| Suno / Udio | $24+ | High | Output license may itself become contested if upstream lawsuit changes | Defer purchase |
| Creatomate | $41 | **High** | Template lives in their Studio editor, not git — full template rebuild in Remotion | 1–2 weekends |
| Submagic / Captions.ai / InVideo | $15–60 | **Very High** | Style is recognizable + bound to vendor catalog of effects | Full pipeline rebuild |
| Bannerbear | $49–99 | High | Templates locked to Bannerbear DSL | 1 weekend per template |
| Make.com | $9–19 | Medium | n8n self-hosted — flow JSON is exportable but not 1:1 | 1 day |
| Zapier | $20+ | Medium | Same as Make | 1 day |
| Airtable Team | $24/user | Medium | Notion / NocoDB / Baserow — schema export then rebuild views | 1–2 days |
| Buffer paid tiers | $5–15/ch | Low | Postiz | 1 day |

**Migration-risk verdict:** the recommended Solid Solo stack is intentionally low-lock — every paid component has a $0 OSS fallback that takes <1 day to swap. Avoid Creatomate, Submagic, Bannerbear, and any "AI-native" video SaaS specifically because lock-in compounds with the YT Inauthentic Content policy (claim #10) — the same template style that makes them fast also makes the channel YPP-ineligible.

---

## 4. MCP / API Stability

Which integrations have a stable public API vs. depend on scraping that breaks?

| Integration | Type | Stability | Notes |
|---|---|---|---|
| arXiv RSS | Public RSS | **Very stable** | Documented at info.arxiv.org/help/rss.html, multi-year stable |
| Reddit `.rss` | Public RSS | **Stable** | Atom XML, no auth, ~100 req/IP/window. Periodic UA tightening |
| YouTube channel RSS (`feeds/videos.xml`) | Public RSS | **Stable** | De-facto stable for years (UNVERIFIED long-term commitment) |
| Hacker News Algolia API | Public REST | **Stable** | Free, no auth, no rate limit at solo scale |
| HF Hub API | Public REST | **Stable** | Documented at huggingface.co/docs/hub/api |
| HF Daily Papers | HTML scrape | Medium | No native RSS; selector breaks if page redesign |
| GitHub Trending | HTML scrape | Medium | No official API; community proxies come and go |
| Substack `/feed` | Public RSS | **Stable** | Per-newsletter; pattern reliable |
| Beehiiv RSS | Public RSS | **Stable** | Same pattern |
| RSSHub Twitter routes | Scrape proxy | **Unstable** | Anchor §7.4: monthly maintenance toil; assume breakage |
| Nitter | Scrape proxy | **Broken** | Most public instances rate-limited since 2023 |
| X API v2 (paid) | Official | **Stable** | $100/mo Basic floor — too expensive |
| Apify Twitter Scraper | Scrape SaaS | Medium | Pay-per-run; vendor patches when X breaks scraping |
| IG Graph API | Official | **Stable but gated** | Requires Business/Creator + app review for `instagram_business_content_publish` |
| YouTube Data API v3 (videos.insert) | Official | **Stable but gated** | Project audit required for non-private uploads on post-2020-07-28 projects (claim #17) |
| YouTube Analytics API | Official | **Stable** | Free, OAuth `yt-analytics.readonly` |
| Anthropic Messages API | Official | **Stable** | Including prompt caching |
| OpenAI API | Official | **Stable** | Including Structured Outputs |
| Gemini API | Official | **Stable** | Free tier: prompts may be used to improve products |
| Notion API | Official | **Stable** | ~3 req/s/integration; file upload still external-URL only (UNVERIFIED) |
| Telegram Bot API | Official | **Stable** | Mature, free |
| Pexels API | Official | **Stable** | Free, key required |
| Pixabay API | Official | **Stable** | Free, key required |
| ElevenLabs API | Official | **Stable** | Pay-per-char above plan budget |

**Stability verdict:** every load-bearing piece in the recommended stack except RSSHub Twitter is on a stable official API. RSSHub Twitter is the single point of operational risk and is **isolated behind a `fetchTweetsByHandle()` abstraction** so the implementation can be swapped to Apify or X API v2 in <1 hour. Treat that as a known monthly maintenance cost.

---

## 5. My Final Recommendation (single specific stack)

For this user — **personal project, solo operator, cost-optimized, manual posting** — the recommended stack is **"Solid Solo" at ~$11–13/mo** with these exact tools at each layer.

| Layer | Specific tool | Why this exact pick |
|---|---|---|
| **Hosting** | Hetzner CPX11 (€4.51/mo) | Cheapest credible 2 vCPU / 2 GB / 40 GB SSD box; Debian 12 |
| **Ingestion engine** | Self-hosted RSSHub + Redis (Docker compose) | One process, 30+ sources, anchor-verified OSS |
| **Native feeds** | arXiv RSS, Reddit `.rss`, YT channel RSS, HN Algolia, HF Hub API, Substack/Beehiiv `/feed` | All anchor-verified or trivially testable |
| **X handles** | RSSHub `/twitter/user/<handle>` with `TWITTER_AUTH_TOKEN` | Only viable free path; isolate behind abstraction |
| **Newsletter inbox** | Kill the Newsletter bridge for TLDR AI + Rundown AI; native RSS for the rest | $0, anchor-validated pattern |
| **Storage sink** | Notion DB (review surface) + JSON-Lines mirror on disk | Notion for human, disk for forensics |
| **Scheduler** | cron on the VPS (hot/warm/cold tiers) | Boring, correct, debuggable |
| **Hard filter** | SQLite SQL query (24h freshness + allowlist + engagement floors + keyword gate) | <50 ms, kills 70–80% before LLM |
| **Embeddings + dedup** | all-MiniLM-L6-v2 local + SQLite + numpy cosine (0.85 drop / 0.75 flag) | $0, <5 ms across 7-day window |
| **LLM ranker** | Claude Haiku 3.5 in batches of 20, JSON tool-use | ~$1.50/mo at 200 items/day; cheapest credible JSON ranker |
| **Approval surface** | Notion Kanban DB + Telegram bot daily digest | Mobile-first, $0 |
| **Drafter** | Claude Sonnet 4.5 + prompt caching on `voice.md` + 5 few-shot examples | Best brevity/tone-per-dollar; ~$5–8/mo |
| **Judge / gate** | Claude Haiku 4.5 with structured `verdict` tool (entailment + originality + length + brand-safety) | <$1/mo; mandatory legal compliance gate |
| **Drafts store** | Git repo `drafts/YYYY-MM-DD/*.json` (canonical) + optional Notion mirror | Free, version-controlled, diff-able |
| **TTS** | ElevenLabs Starter ($5/mo, ~30K chars) | Best voice quality, ~300 short videos/mo budget |
| **TTS fallback** | Microsoft Edge TTS via `edge-tts` Python | Free auto-fallback when ElevenLabs budget hits 10% |
| **Captions** | faster-whisper `large-v3` on M-series Mac | Word-level timestamps, realtime+, $0 |
| **Tweet screenshot** | Playwright primary + React `<TweetCard>` fallback | Authenticity vs. reliability — fall through automatically |
| **Renderer** | Remotion (local on Mac) | Deterministic React/CSS-in-video, $0 personal license |
| **Music** | Pixabay Music — 30 hand-curated tracks across 5 mood folders | Zero attribution, commercial cleared YT+IG, $0 |
| **SFX** | freesound.org CC0-filtered (15–20 sounds) | $0, attribution-free |
| **Audio mixing** | ffmpeg two-pass `loudnorm` (I=-14, TP=-1) + `sidechaincompress` for ducking | One ffmpeg call, $0 |
| **License audit trail** | `assets/music/license.json` committed to repo, mandatory selection-time lookup | Hard fail if track missing → forces operator hygiene |
| **File hosting** | Cloudflare R2 free tier (10 GB) | $0, zero egress, S3-compatible |
| **Queue UX** | Notion DB with three views (Today / Kanban / Calendar) | Mobile UX, video preview, file attach |
| **Notification** | Python Telegram bot, daily 7:30am digest from cron | Push-to-phone, $0 |
| **Posting** | Manual from phone (Notion → Photos → IG/YT) | Saves $10/mo, satisfies editorial gate, avoids API audit risk |
| **Analytics** | Manual CSV export weekly (T0–T2 months) → IG Graph + YT Analytics API later | 5 min/Sunday, build API ingest only after 60 posts |
| **Feedback loop** | `feedback_loop.py` weekly cron → top-quartile JSON fed as few-shots into Sonnet drafter prompt | Closes the loop without becoming a data engineer |
| **Bio-link / UTM** | dub.co free OR self-hosted Yourls + Google Analytics 4 | $0, attribution to newsletter signups |

**Total monthly: ~$11–13** (€4.51 VPS + $5 ElevenLabs + ~$5–8 Anthropic + ~$1 R2 above free tier in heavy months).

### Why this exact stack and not the others

1. **Frugal Solo ($5/mo)** is tempting but **costs more in the operator's time than it saves in dollars**. Gemini Flash free tier requires 1.5–2× more prompt iteration to match Sonnet's tone, and the "prompts may be used to improve products" clause is a real concern for a *brand-voice* asset. Edge TTS works but ElevenLabs Starter at $5 buys ~300 videos of materially better narration — directly correlated with the YT Inauthentic Content "meaningful difference" test (claims #9–11). Spending $6 to remove voice quality as a failure mode is the right trade.

2. **Polished Solo ($35–55/mo)** is **premature spending**. Epidemic Sound's takedown protection and Auphonic's leveling matter when there's revenue to protect; Pixabay + ffmpeg cover 80% of the value at $0. Spend the saved $30/mo on a newsletter tool (Beehiiv) or a domain — both monetizable assets, unlike a slightly-better music library.

3. **Avoid Creatomate / Submagic / Bannerbear path entirely.** Two reasons: $40+/mo recurring cost violates the cost-discipline constraint, and template-driven output is the *exact* failure mode YT's Inauthentic Content policy (claim #10) targets. The Remotion learning curve is 1–2 weekends; that's a one-time cost you pay once and never again.

4. **Buffer / Postiz auto-posting is explicitly deferred** to Tier 2. The user has chosen manual posting — that choice saves $10/mo and ~10 hours of API audit work (IG app review + YT API audit, anchor claims #14 + #17), and is the editorial gate that protects against the YT Inauthentic Content rule. Re-evaluate only if posting time sustains >30 min/day.

5. **Notion is the queue, git is the source of truth.** This dual-store pattern shows up at three layers (drafts, queue, license audit) and is the lock-in mitigation: if Notion's terms change, every load-bearing data structure is already in git.

The complete pipeline runs end-to-end on **one €5 VPS plus a Mac for rendering**, costs less than a streaming subscription, and is migratable off any single vendor in <1 day. That is the stack to build.

---

*Anchor research file: `/Users/mnuqwe/Desktop/workspace-hub/personal/ai-news-short-form-automation-2026-06-06.md`. Layer docs: `../layers/01-ingestion.md` … `../layers/06-manual-posting-feedback.md` (relative to this file, in the same repo). Re-verify all UNVERIFIED pricing and policy claims at vendor pricing pages and `support.google.com/youtube/answer/1311392` before committing.*

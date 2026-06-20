# Cost Optimization — AI News Shorts (Unified)

> ⚠️ **As built, recurring cost is $0/month.** This doc budgets ElevenLabs + a Haiku ranker + a Hetzner VPS (~$11–22/mo "Solid Solo"). None of those exist in the build: TTS is local **Kokoro-82M**, LLM is the **Claude Code subscription** (or local fallbacks), rendering is local **HyperFrames**, and there is **no VPS** — everything runs on the operator's Mac. Treat the tier ladder below as a *future-scaling* reference only. See [`../architecture/AS-BUILT.md`](../architecture/AS-BUILT.md) §1.

> Owner: Cost optimization lead | Project: ai-news-shorts | Last updated: 2026-06-06
> Scope: Cross-layer cost synthesis. Pulls from `00-anchor-digest`, `layers/01-ingestion.md`, `02-filter-rank.md`, `03-drafting.md`, `04-asset-assembly.md`, `05-music-audio.md`, `06-manual-posting-feedback.md`.

> **2026-06-06 amendment — Claude Code as LLM:** The user already has a paid Claude Code subscription. The Filter/Rank and Drafting layers can be powered by Claude Code (Sonnet) at **$0 marginal LLM cost** instead of $7–12/mo of Anthropic API. See [`claude-code-as-llm.md`](claude-code-as-llm.md) for the pattern, slash-command setup, and fallback plan.
>
> **2026-06-06 amendment — Kokoro replaces ElevenLabs as primary TTS.** Kokoro-82M (open weights, Apache 2.0, released Jan 2025 by Hexgrad) ranks at the top of open-weight TTS on TTS Arena and runs locally on M-series Mac. Quality is comparable to ElevenLabs Starter for narration. Replaces the $5/mo ElevenLabs line item with **$0**. ElevenLabs is now the upgrade path only when voice cloning matters. See [`../layers/04-asset-assembly.md`](../layers/04-asset-assembly.md) §TTS table.
>
> **Combined net effect:** LLM line items drop by ~$10/mo (Claude Code) AND TTS line item drops by $5/mo (Kokoro). Revised starting budget: month 1 ≈ **$0–5**, month 3 ≈ **$5–10**, month 6 ≈ **$10–25** (rather than $25–40). The Anthropic API and ElevenLabs rows below remain as **paid fallbacks / upgrade paths**.

## Operating assumptions

- **Volume baseline:** 3 posts/day = 90 posts/month, ~200 ingested items/day post-filter (~6,000/mo), 30–60s 9:16 vertical video, IG Reels + YT Shorts (manual posting), one operator.
- **Cross-platform:** Manual posting layer means **no scheduler bill** at baseline. The pipeline ends at "publish-ready MP4 + caption draft" in a Notion queue.
- **Compliance constraint:** Every video must inject "meaningful original commentary" (YT Inauthentic Content rule, anchor claims #8–#11) — this is what locks ElevenLabs/Edge-TTS + faster-whisper into the stack as non-negotiable, not a nice-to-have.
- **Verification status:** All vendor pricing is marked UNVERIFIED unless directly observed in anchor research. Re-verify at vendor pricing pages before committing budget.

---

## 1. Master cost matrix (per layer × tier)

Tier 0 = free / hobby. Tier 1 ≈ $10–30/mo. Tier 2 ≈ $50–100/mo. Tier 3 = >$100/mo.

| Layer | Tier 0 (free) | Tier 1 ($10–30) | Tier 2 ($50–100) | Tier 3 (>$100) |
|---|---|---|---|---|
| **Infra (shared VPS)** | Local laptop or Oracle Free Tier ARM ($0) | Hetzner CPX11 €4.51 ≈ **$5/mo** | DigitalOcean 4GB droplet $24/mo | AWS t3.medium reserved ~$30 + observability $50 |
| **Ingestion** | Public RSSHub + native RSS + cron on laptop ($0) | Self-hosted RSSHub + Notion DB + cron on shared VPS (**included in $5 VPS**) | + Apify burst budget $10–25 + Supabase Pro $25 | + X API v2 Basic $100 (UNVERIFIED) |
| **Filter / Rank** | Local Llama 3.2 8B via Ollama on home Mac ($0) OR Gemini Flash free tier | Claude Haiku 3.5 batched, MiniLM local, SQLite (**~$1.50/mo**) | Claude Sonnet 4 + OpenAI text-embedding-3-small (**~$6–10/mo**) | Sonnet + pgvector Supabase Pro + dedicated ranker model (**~$30/mo**) |
| **Drafting** | Gemini 2.5 Flash free tier (1,500 RPD; prompts used to train) | Claude Sonnet 4.5 + Haiku judge w/ prompt caching (**~$5–10/mo**) | Sonnet + occasional Opus "hero" posts (**~$25–40/mo**) | Sonnet + Opus + RAG over past drafts (**~$50–80/mo**) |
| **Asset Assembly** | Remotion + Edge TTS + faster-whisper + Playwright local ($0) | + ElevenLabs Starter $5/mo (**~$5/mo**) | + Storyblocks B-roll $15 + ElevenLabs Creator $22 (**~$40–55/mo**) | Creatomate $41 + ElevenLabs Pro $99 + Remotion Lambda $30 (**~$170/mo**) |
| **Music / Audio** | Pixabay Music + freesound CC0 + ffmpeg loudnorm ($0) | Uppbeat Premium $6.99 OR Epidemic Sound Personal $9–12 | Artlist $16–25 + Auphonic $11 (**~$27–36/mo**) | Suno Pro $24 + Artlist + Auphonic + ZapSplat Gold $5 (**~$55+/mo**) |
| **Posting / Feedback** | Notion free + Telegram bot + manual CSV analytics ($0) | + Cloudflare R2 free tier + API analytics (**~$0–2/mo**) | + Buffer Essentials $5/ch × 2 = $10 OR Postiz Team $39 | Postiz Pro $49 + Notion Plus $10 + GA4 + dashboards |

### Stack-total monthly cost by tier combination

Each row picks one option per layer; totals are realistic monthly recurring spend at 3 posts/day.

| Stack tier | Ingestion | Filter | Drafting | Assembly | Music | Posting | Infra | **Stack total / mo** |
|---|---|---|---|---|---|---|---|---|
| **All Tier 0** | RSSHub public + native RSS | Gemini Flash free | Gemini Flash free | Remotion + Edge TTS | Pixabay | Notion + Telegram | Laptop | **$0** |
| **Recommended baseline (mostly T0/T1)** | RSSHub self-host | Haiku ranker | Sonnet 4.5 + Haiku judge | Remotion + ElevenLabs Starter | Pixabay | Notion + Telegram | Hetzner $5 | **~$16–22** (5 + 1.50 + 7 + 5 + 0 + 0) |
| **Mid-tier (T1)** | + Apify burst $15 | Haiku | Sonnet | Remotion + ElevenLabs $5 | Uppbeat Premium $7 | Notion + R2 | Hetzner $5 | **~$40–48** |
| **Premium (T2)** | + Apify $25 + Supabase Pro $25 | Sonnet ranker $6 | Sonnet + Opus hero $30 | Remotion + ElevenLabs Creator $22 + Storyblocks $15 | Epidemic $12 | Buffer $10 | Hetzner $5 | **~$150** |
| **Maxed (T3)** | X API Basic $100 + Apify $25 | Sonnet | Sonnet + Opus + RAG $60 | Creatomate $41 + ElevenLabs Pro $99 | Suno + Artlist $50 | Postiz Pro $49 | DO 4GB $24 | **~$450+** |

**Bottom line:** the recommended baseline lands at **~$20/mo all-in**; this matches the anchor digest's "Budget" tier (~$26/mo) and the cumulative ladder estimates in each layer doc.

---

## 2. Cost-killer recommendations (top 5 places to save)

### 1. Self-host RSSHub instead of paying for X API or Apify
- **Anchor:** ingestion-layer choice. X API v2 Basic is **$100/mo** for 10K reads (UNVERIFIED), Apify is **$0.40/1K tweets pay-as-you-go** (UNVERIFIED).
- **Saving:** ~$95–100/mo by self-hosting RSSHub on a $5 Hetzner CPX11.
- **Caveat:** anchor §7.4 risk #2 — RSSHub Twitter routes break ~monthly when X tightens anti-scraping. Budget 2–4 hrs/mo of maintenance toil. Keep Apify as a **burst-only** fallback (cap at $20/mo via env var `MAX_APIFY_RUNS_PER_DAY`).

### 2. Use Claude Haiku for filter/rank, not Sonnet
- **Anchor:** filter-rank layer. Sonnet on the ranker = ~$5.50/mo; Haiku 3.5 = ~$1.50/mo at 200 items/day batched 20×.
- **Saving:** **~$4/mo** with negligible quality cost — the ranker only scores items 1–10 against a rubric. Quality loss matters only at the *drafting* step.
- **Pair with:** prompt caching on the system block (90% read discount) and a daily call cap (`MAX_LLM_CALLS_PER_DAY=500`).

### 3. Stay manual on posting until volume forces it
- **Anchor:** posting layer + anchor §7.1. Buffer Essentials = $5/channel × 2 = **$10/mo**; Postiz SaaS Team = **$39/mo** (RSS auto-post unlocked).
- **Saving:** **$10–39/mo** for as long as 3 posts/day takes <15 min hand-posting.
- **Trigger to upgrade:** sustained >30 min/day or >5 posts/day. Until then, $0.

### 4. Pixabay Music for first 90 days, not Epidemic Sound
- **Anchor:** music layer. Epidemic Sound Personal = $9–12/mo (UNVERIFIED 2026); Uppbeat Premium = $6.99/mo (UNVERIFIED).
- **Saving:** **$7–12/mo** during the validation window. Pixabay Content License clears commercial use on YT and IG with no attribution.
- **Cost of the cheap path:** 1 in ~30 chance of a false-positive Content ID claim per month (some Pixabay tracks have been re-uploaded by bad actors). Dispute resolution is ~7 days. The trigger to upgrade is **first claim** OR **1K followers**, whichever lands first.

### 5. Local TTS + faster-whisper instead of Submagic/Captions.ai
- **Anchor:** asset-assembly layer. Submagic ≈ $23/mo, Captions.ai ≈ $10–25, both with template-style output that is **explicitly targeted** by YT's claim #10 ("AI-generated content made with generic templates").
- **Saving:** **$15–25/mo** AND lower YPP-eligibility risk. Edge TTS via the `edge-tts` Python package is free and "good enough"; ElevenLabs Starter at $5/mo is the quality jump worth paying for. faster-whisper local with `large-v3` on Apple Silicon produces word-level timestamps competitive with paid tools.

**Summary of savings vs. naive SaaS-shortcut stack:**

| Naive stack | Cost-optimized choice | Monthly saving |
|---|---|---|
| X API Basic | RSSHub self-host | ~$95 |
| Sonnet ranker | Haiku ranker | ~$4 |
| Buffer Essentials | Manual posting | ~$10 |
| Epidemic Sound | Pixabay (first 90 days) | ~$10 |
| Submagic | Edge TTS + faster-whisper | ~$20 |
| **Total** | | **~$139/mo saved** |

---

## 3. One-time vs recurring costs

### One-time (setup) costs

| Item | Cost | Notes |
|---|---|---|
| Domain name (newsletter CTA destination) | **$10–15/yr** | Namecheap / Cloudflare; ~$1/mo amortized |
| Mac with M-series for local Remotion + faster-whisper + Ollama | **$0 if owned, $1500–3500 if buying** | M2 Pro (16GB) clears the bar; M3 Max for local Llama 70B is overkill at this volume |
| Initial Pixabay/freesound curation (~25 music + 20 SFX tracks) | **2 hrs operator time** | One-shot manual download into `assets/music/<mood>/` |
| Remotion `Composition.tsx` build | **8–16 hrs operator time** (1–2 weekends) | Reusable forever; biggest setup cost |
| YouTube API audit application | **$0 + 1–4 weeks calendar time** | MUST apply day 1 (anchor claim #17) — uploads stay private until passed |
| IG Business / Facebook App Review for `instagram_business_content_publish` | **$0 + 1–3 weeks** | Required only if/when you switch to auto-posting; defer |
| Logo + brand assets (channel handle, color palette, font) | **$0 (Figma free) – $300 (designer)** | One-shot |
| **Total one-time** | **~$10/yr (domain) + ~16 hrs operator time + optional Mac** | Hardware is the only material spend; everything else is time |

### Recurring (monthly) costs at recommended baseline

| Item | Cost / mo |
|---|---|
| Hetzner CPX11 VPS (RSSHub + n8n + cron + Postgres/SQLite) | **$5** |
| Domain (amortized) | **~$1** |
| Claude Haiku ranker + Sonnet drafter + Haiku judge | **~$7** (Tier 1 math: $1.50 ranker + $5 drafting + buffer) |
| ElevenLabs Starter | **$5** |
| Cloudflare R2 (video hosting) | **$0** (free tier 10 GB) |
| Backblaze B2 backup | **$0** (free tier 10 GB) |
| Notion / Telegram / faster-whisper / Remotion / Edge TTS / Pixabay | **$0** |
| **Recurring total** | **~$18/mo** |

This is the floor. Every additional dollar buys quality margin (Sonnet ranker, Epidemic music, Storyblocks B-roll), not capacity.

---

## 4. Free alternatives review (where each layer can run truly free)

| Layer | Free path | Caveats / hidden costs |
|---|---|---|
| **Ingestion** | Public RSSHub (rsshub.app) + native RSS for Reddit/arXiv/YT/HN | Aggressive rate limits; Twitter routes throttled hourly — **not production-grade**. Acceptable for first 7 days. |
| **Filter / Rank** | Local Llama 3.2 8B via Ollama OR Gemini 2.5 Flash free tier | Llama needs 6+ GB RAM (forces $20 VPS or home Mac); Gemini Flash free uses prompts to train Google's models — acceptable for a non-secret pipeline but be aware. |
| **Drafting** | Gemini 2.5 Flash free (1,500 RPD) | Same training-data caveat. Tone is verbose; brand-voice quality below Sonnet. Fine for the first 30 days of validation. |
| **Asset Assembly** | Remotion personal license + Edge TTS + faster-whisper local | Remotion personal license requires revenue <$10K/yr (UNVERIFIED 2026 license terms). Edge TTS is **unofficially** wrapped — Microsoft could break it. Fallback to Piper TTS if Edge breaks. |
| **Music** | Pixabay Music + freesound CC0 | Catalog overlap with other AI-news creators → ~1/mo Content ID false-positive on YT, ~7-day dispute. License is solid; the dispute toil is the cost. |
| **Posting** | Notion free + Telegram bot + manual posting | Notion free is unlimited blocks for 1 user but file-attachment ceiling UNVERIFIED — assume R2 hosting needed once library >5 GB. Telegram bot is genuinely free forever. |
| **Infra** | Oracle Cloud Free Tier ARM (4 OCPU, 24 GB RAM) | Oracle has reclaimed unused free instances historically — can lose your VPS without warning. Hetzner €4.51 is cheap insurance. |

**Truly free stack total:** $0/mo, with these acknowledged costs:
- Public RSSHub unreliability (loses ingestion for hours/day randomly)
- Drafting tone quality 1 notch below Sonnet (more time fixing drafts)
- ~1 false-positive Content ID claim/mo (1–2 hrs dispute work)
- Oracle Free Tier eviction risk (rebuild VPS once or twice in 12 months)

For a 30-day format-validation window: **the all-free stack is correct**. For sustained operation past day 30: **spend the $18/mo to remove the operational tax**.

---

## 5. Where NOT to cheap out (pay for these)

### Pay for: Voice quality (ElevenLabs Starter, $5/mo)
Voiceover is the layer that satisfies YT's "meaningful original commentary" test (anchor claim #9). Edge TTS is "good enough" but ElevenLabs is meaningfully more natural; on a content channel, voice quality correlates with retention and subscription rate. **$5/mo is rounding error against the YPP eligibility risk.**

### Pay for: Drafting model (Sonnet 4.5, ~$5–10/mo)
The drafting LLM produces the brand voice and the original commentary. Cheaping out to Haiku for drafting saves ~$4/mo but produces ~1.5–2× more revisions; you spend that saving back in operator time within a week. Sonnet 4.5 + prompt caching is the right floor.

### Pay for: Self-hosted VPS (Hetzner, $5/mo)
The "all-free, run on laptop" path breaks the day your laptop sleeps mid-fetch. A $5 always-on VPS is the cheapest reliability you can buy. Don't cheap out and use Oracle Free Tier ARM as the *primary* — Oracle has historically reclaimed unused capacity.

### Pay for: Music license at scale (Uppbeat Premium $7/mo or Epidemic $9–12/mo at 1K followers)
Once any monetization signal lands, the cost of one Content ID false-positive (1 day of revenue + 7-day dispute) exceeds the monthly subscription. Free Pixabay is correct only during the unmonetized validation window.

### Cheap out on (commodity, plenty of parity):
- **Filter/rank model** (Haiku is fine; Sonnet adds ~$4/mo for marginal ranking gains).
- **Vector store** (SQLite + numpy beats pgvector at <10K vectors).
- **Storage** (Cloudflare R2 free tier covers 10 GB; Backblaze B2 free covers backups).
- **Captions** (faster-whisper local is competitive with paid APIs).
- **Scheduler** (cron > Make.com > Zapier; manual posting > all schedulers at <5 posts/day).
- **B-roll** (Pexels + Pixabay free APIs are sufficient; defer Storyblocks/Envato).

---

## 6. Scaling cost projection (1 / 5 / 10 posts per day)

Assumptions held constant: same 200 ingested items/day (filter throughput doesn't change with output volume — output volume just changes which items get drafted/rendered).

| Component | 1 post/day | 3 posts/day (baseline) | 5 posts/day | 10 posts/day |
|---|---|---|---|---|
| **VPS** | $5 | $5 | $5 | $24 (need 4 GB RAM for parallel Remotion) |
| **Ingestion** (LLM rerank + dedup) | ~$0.50 | ~$1.50 | ~$2.50 | ~$5 |
| **Drafting LLM** (Sonnet + Haiku judge) | ~$2 | ~$7 | ~$12 | ~$24 |
| **TTS** (ElevenLabs chars) | $5 (Starter) | $5 | $22 (Creator tier) | $22 |
| **Music subscription** | $0 (Pixabay) | $0 → $7 (Uppbeat Premium at 1K) | $7 | $12 (Epidemic) |
| **Storage / bandwidth (R2)** | $0 free tier | $0 free tier | $0–2 | $5–10 (likely past 10 GB) |
| **Scheduler** | $0 manual | $0 manual | $10 (Buffer 2 channels — manual posting breaks at this cadence) | $39 (Postiz SaaS Team) |
| **Backup / storage** | $0 | $0 | $0 | $5 (B2 paid tier) |
| **Domain / amortized** | $1 | $1 | $1 | $1 |
| **Stack total / mo** | **~$13** | **~$20** | **~$60** | **~$140** |
| **Per-post cost** | $0.43 | $0.22 | $0.40 | $0.47 |

**Key inflection points:**

- **3 → 5 posts/day:** Manual posting time crosses ~30 min/day → need scheduler ($10–39/mo). This is where the "save by going manual" advantage stops paying.
- **5 → 10 posts/day:** Need parallel rendering (4 GB RAM VPS), bigger TTS plan, and a scheduler. Per-post cost actually rises slightly because of fixed-overhead amortization breakdown, then flattens.
- **At 10/day:** Consider Remotion Lambda for cloud render burst (~$0.50/render UNVERIFIED) if local Mac becomes a bottleneck, otherwise stay local.

**Cost does not scale linearly with output** — the economics actually improve up to ~3 posts/day (fixed VPS + ranker amortizes), then climb again past 5 posts/day. The "sweet spot" is 2–3 posts/day at ~$20/mo.

---

## 7. Hidden costs

These don't appear in any layer doc but affect the real out-of-pocket.

| Hidden cost | Estimate | Notes |
|---|---|---|
| **Domain name** | $10–15/yr | Bio link / newsletter destination. Required for proper UTM tracking. |
| **Email (transactional + newsletter sender)** | $0 (Beehiiv free up to 2,500 subs) – $39/mo (Beehiiv Grow at 10K subs) | Newsletter is the actual monetization path per anchor §6.1. Cost lands in the "audience" budget, not the pipeline. |
| **Bandwidth out from VPS** | Hetzner CPX11 includes 20 TB/mo — non-issue at this volume | One render upload to R2 ≈ 5–15 MB; even 10 posts/day stays well under. |
| **R2 storage egress** | $0 (Cloudflare R2 has zero egress fees) | Critical advantage over S3 — pick R2. |
| **Backblaze B2 backups** | $0 free tier (10 GB), $0.005/GB/mo paid | Solo project rarely exceeds free tier. |
| **Mac electricity (if local rendering)** | ~$3–5/mo on M-series Mac (idle + render bursts) | Negligible; mentioned because anchor task asked. |
| **VPS electricity** | Embedded in $5/mo Hetzner price | n/a — no separate cost. |
| **Apple Developer / iCloud Drive** | $0 if existing account; $0.99/mo iCloud 50 GB if needed for video sync to phone | Optional — Dropbox free 2GB or Notion attachment works. |
| **GitHub (private repo for code + voice corpus)** | $0 free private repos | Public repo for the canonical drafts archive is also $0. |
| **Payment processing (Stripe / sponsorship intake)** | 2.9% + $0.30 per transaction | Only kicks in once you have sponsorship revenue — defer. |
| **Tax / accounting** | $0–500/yr depending on jurisdiction | Solo creator income; talk to an accountant once revenue >$1K/mo. |
| **YouTube channel verification (phone SMS)** | $0 | Required for >15 min uploads (irrelevant for Shorts). |
| **Trademark / brand registration** | $0–350 (USPTO) | Defer until 5K+ followers and a sponsorship inbound. |
| **Operator time** | 5–10 min/day posting + 30 min/wk analytics review = ~5 hrs/mo | At any reasonable hourly rate, this is the largest "cost." A scheduler at $10/mo saves ~3 hrs/mo — break-even at $3/hr operator time. |

**Realistic all-in monthly out-of-pocket** (recommended baseline + hidden): **~$20–25/mo** including the domain. This is the number to defend in a budget.

---

## 8. Recommended starting budget (month 1, 3, 6)

Assumes solo operator, 3 posts/day target, manual posting throughout months 1–6.

### Month 1 — Validate the format ($0–10)
- **Goal:** Ship 30 videos. Find out if the channel resonates before spending.
- **Spend:**
  - Hetzner CPX11 VPS: $5
  - Domain: $1 amortized (or skip; bio link can be a Beehiiv URL)
  - Everything else: free tiers (Gemini Flash drafting, Pixabay music, Edge TTS, public RSSHub for first week then self-host on the $5 box, Notion + Telegram free, manual posting, manual analytics CSV)
- **Realistic month 1: $5–10**

### Month 3 — Stabilize quality ($18–25)
- **Goal:** Quality that justifies follower growth. Lock in the voice + format.
- **Add:**
  - Switch drafter to Claude Sonnet 4.5 + Haiku judge (~$7/mo)
  - Add ElevenLabs Starter ($5/mo) — voiceover quality jump
  - Switch ranker to Claude Haiku ($1.50/mo)
  - R2 storage for video hosting ($0 free tier)
- **Realistic month 3: $18–25**

### Month 6 — Pre-monetization polish ($25–40)
- **Goal:** Channel at ~1K–5K followers, first sponsorship inbound. Eliminate operator toil.
- **Add:**
  - Upgrade music to Uppbeat Premium $7 OR Epidemic Sound Personal $9–12
  - Optional: ElevenLabs Creator $22 if voice clone needed
  - Optional: Apify burst budget $10 if RSSHub Twitter routes degrade
  - Buy domain if not already ($10–15/yr → $1/mo amortized)
- **Realistic month 6: $25–40**

### What does NOT get spent in months 1–6
- Auto-poster (Buffer / Postiz SaaS) — defer until sustained >30 min/day posting
- Sonnet ranker / Opus drafter — defer unless Haiku/Sonnet observably underperform
- Storyblocks / Envato B-roll — defer; Pexels + Pixabay APIs are free and sufficient
- Suno / Udio paid — defer pending RIAA lawsuit clarity
- X API v2 Basic — defer indefinitely; RSSHub + Apify burst is the right path
- Auphonic — defer; ffmpeg loudnorm is competitive for spoken-word at <5 posts/day

### 6-month cumulative spend
**~$130–180 across the first 6 months.** Roughly:
- M1: $5–10
- M2: $10–18
- M3: $18–25
- M4: $20–30
- M5: $25–35
- M6: $25–40
- **Total: ~$103–158** plus one-time $10 domain + ~16 hrs operator time for Remotion build.

---

## 9. Summary table — final recommendation

| Layer | Pick (recommended) | Cost / mo | Why |
|---|---|---|---|
| Infra | Hetzner CPX11 (€4.51) | $5 | Always-on, cheap, predictable |
| Ingestion | Self-hosted RSSHub + native RSS + cron + Notion DB | $0 (on shared VPS) | OSS, single dependency, replayable |
| Filter / Rank | Claude Haiku 3.5 batched + MiniLM local + SQLite | ~$1.50 | Cheapest credible JSON ranker; quality only matters at drafting |
| Drafting | Claude Sonnet 4.5 + Haiku judge + prompt caching | ~$5–10 | Best brevity + tone; caching cuts input cost 90% |
| Asset Assembly | Remotion + ElevenLabs Starter + faster-whisper + Playwright | ~$5 | Free framework; ElevenLabs is the ONE quality bump worth paying for |
| Music | Pixabay (M1–M3) → Uppbeat Premium (M3+) | $0 → $7 | Free to validate; pay once monetization signals land |
| Posting / Feedback | Notion + Telegram bot + manual + R2 free + API analytics | $0–2 | Manual saves $10–39/mo until volume forces upgrade |
| Domain | Cloudflare or Namecheap | ~$1 amortized | Bio link / newsletter UTM destination |
| **Total recommended baseline** | | **~$18–22/mo** | Floor; quality margin scales linearly above this |

This stack matches the anchor digest's "Budget" tier ($26/mo) with slight savings from manual posting. It is the right home for at least 6 months of solo operation.

---

## 10. Watchlist — costs to re-verify quarterly

All of the following were marked UNVERIFIED in layer docs and should be refetched at vendor pricing pages every 90 days:

- Anthropic API rates (Haiku, Sonnet, Opus 1M-token prices)
- OpenAI API rates (GPT-4o, GPT-4o-mini, embeddings)
- Google Gemini pricing tiers + free RPD limits
- ElevenLabs character budgets per tier
- Hetzner CPX11 pricing (€4.51 was a 2024–25 figure)
- Notion free-tier file-attachment ceiling
- Cloudflare R2 free egress (currently $0/GB out)
- Buffer / Postiz pricing (anchor verified $5/$29/$39/$49/$99 tiers)
- Uppbeat / Epidemic Sound subscription tiers
- Pixabay Content License terms (especially the cross-platform commercial clause)
- YT Inauthentic Content policy interpretation in YPP review (re-verify support.google.com/youtube/answer/1311392 quarterly)
- IG Graph API rate limits + permission requirements (developers.facebook.com)
- YT Data API videos.insert quota + audit requirements

A 30-minute quarterly re-verification is the cheapest insurance against budget surprises.

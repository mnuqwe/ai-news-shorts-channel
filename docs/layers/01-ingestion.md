# Ingestion Layer
> Layer: 01-ingestion | Project: ai-news-shorts | Last updated: 2026-06-06

> ⚠️ **Design-era spec — superseded by the live path.** This describes the legacy batch ingester (`scripts/ingest.py` + `sources.yaml` + RSSHub), which ran end-to-end **once** (2026-06-06) and is no longer the live entry point. The live pipeline discovers candidates by **scraping Reddit `/hot/` with headless Playwright + pasted URLs + reading the newest `data/raw/*.jsonl` read-only** — see `scripts/pipeline/sources.py` and [`../architecture/AS-BUILT.md`](../architecture/AS-BUILT.md) §6. The 30-feed/RSSHub/X-abstraction material below applies only to the legacy `ingest.py`.

## Purpose

Pull raw AI-news items from 30+ heterogeneous sources (X/Twitter accounts, company blogs, arXiv, Hugging Face, Reddit, newsletters, podcasts, YouTube channels, GitHub trending, Product Hunt, Hacker News) into a single normalized stream that the downstream filter / rank / draft / render layers can consume without caring where an item came from.

The ingestion layer is the load-bearing wall of the whole pipeline. If it breaks (most likely on the X side, where anti-scraping defenses change ~monthly per anchor §7.4 risk #2), the rest of the system has nothing to work on. So the design priority is:

1. **Maximize free / native feeds** (RSS / Atom / native APIs that don't need auth or paid tiers).
2. **Isolate the fragile parts** (X scraping) behind a small abstraction so they can be swapped without rewriting downstream code.
3. **Stay cheap** — solo operator, manual posting downstream, so recurring SaaS for ingestion is rejected unless there's no alternative.

Out of scope for this layer: filtering, ranking, deduplication beyond URL/hash, drafting, screenshotting, voice generation, rendering, posting. This layer's only job is "fetch + normalize + persist + emit `new-item` events."

---

## Inputs / Outputs (contract)

**Inputs (external):**
- 30+ source endpoints (RSS URLs, RSSHub routes, Reddit `.rss` URLs, arXiv RSS, YouTube channel RSS, HF Daily Papers HTML page, newsletter archive URLs, GitHub trending API, HN Algolia API).
- Cron / scheduler tick (every 30 min default; tunable per source).

**Outputs (downstream contract — single normalized record per item):**

```jsonc
{
  "id": "sha256(url)|sha256(source+source_handle+posted_at+title)",   // stable primary key
  "source": "x | rss | reddit | arxiv | hf_papers | yt | gh_trending | hn | ph | newsletter",
  "source_handle": "OpenAI | r/LocalLLaMA | huggingface.co/papers | ...",
  "url": "canonical permalink (HTTPS, no tracking params)",
  "title": "string, max 280 chars",
  "body": "string, full text where available, else null",
  "author": "string | null",
  "posted_at": "ISO 8601 UTC",
  "ingested_at": "ISO 8601 UTC",
  "raw_payload": "jsonb of original feed entry for forensic re-parsing",
  "embeddings": null,     // populated by filter/rank layer, not here
  "score": null,          // populated by filter/rank layer
  "status": "raw",        // raw -> filtered -> drafted -> queued -> posted
  "tags": []              // populated by filter/rank layer
}
```

**Side-effect:** insert into `items` table; if duplicate by `id`, no-op.

**Event emission (optional):** `INSERT` trigger or polling consumer downstream. For solo-operator scale, polling is fine — no message bus needed.

---

## Recommended primary stack

**Verdict:** **Self-hosted RSSHub (Docker) on a Hetzner CPX11 VPS (€4.51 / mo) + native RSS where available + Notion DB as the storage sink + plain `cron` on the same VPS for scheduling.** Total: **~€5 / mo (~$5.50)**.

Why this combination wins for the constraints:

| Constraint | How the stack satisfies it |
|---|---|
| Cost-optimized | One €4.51 VPS covers RSSHub + cron + a tiny ingestion script. Notion free tier covers storage indefinitely at solo-operator volume. |
| Solo operator | RSSHub centralizes ~80% of source types behind one self-hostable service — one process to monitor, one log to tail. |
| Manual posting downstream | Notion DB is a human-friendly review surface; user can read items in Notion before they hit drafting. No posting-API entanglement. |
| Resilience on X | RSSHub Twitter routes break per anchor §7.4 risk #2. Self-hosting means we can pin a known-good RSSHub commit and roll forward when routes are fixed upstream — public instances move without warning. |
| Open-source / self-hostable | RSSHub is AGPL/MIT (anchor verified, claim #0); cron is POSIX; Notion has a free API; everything is replaceable. |

**Specific configuration (recommended):**

- **VPS:** Hetzner CPX11 — 2 vCPU AMD, 2 GB RAM, 40 GB SSD, 20 TB traffic — €4.51 / mo (UNVERIFIED at €4.51 exact for 2026 pricing; Hetzner price page is the source of truth).
- **OS:** Debian 12 or Ubuntu 24.04 LTS.
- **Runtime:** Docker + Docker Compose (RSSHub official compose).
- **RSSHub config:** `CACHE_TYPE=redis`, Redis sidecar in same compose, `CACHE_EXPIRE=600` (10 min), `REQUEST_RETRY=2`, Twitter routes via `TWITTER_AUTH_TOKEN` env (UNVERIFIED — RSSHub's Twitter route documentation is the source of truth and changes frequently).
- **Storage sink:** Notion DB with the schema above. Use the official Notion API (free, 3 req/s rate limit per integration token — UNVERIFIED rate limit number, primary source: developers.notion.com).
- **Ingestion script:** small Node.js or Python program that reads a YAML source list, fetches each feed (most via RSSHub, some directly), normalizes to the contract, and upserts into Notion. Runs from `cron` on the same VPS every 30 min.
- **Logs:** `journalctl` for cron output; RSSHub logs via `docker compose logs`. No paid observability.

**Why not Postiz / n8n / Make.com:** they are scheduling/posting tools with ingestion as a side-feature; for the ingestion layer specifically, a 100-line cron script is simpler, cheaper, and more debuggable. n8n can replace the cron script later (Tier 1 upgrade) without changing anything upstream.

---

## Alternatives (and why not)

### Ingestion engine (the thing that fetches and normalizes feeds)

| Option | Cost | Auto. (1-5) | Effort (1-5) | Why not primary |
|---|---|---|---|---|
| **Self-hosted RSSHub** *(primary)* | $5/mo VPS | 5 | 3 | — |
| Public RSSHub instance (rsshub.app) | $0 | 5 | 1 | UNVERIFIED uptime; aggressive rate limits; Twitter routes throttled; unsuitable for daily production polling. Fine for prototyping. |
| Nitter (Twitter-only) | $0 self-host | 4 | 3 | UNVERIFIED — most public Nitter instances were rate-limited / blocked by X in 2023-2024 and the project's maintenance status as of 2026 is unclear. Treat as unreliable; do not depend on. |
| Apify "Twitter Scraper" actor | Pay-per-run, ~$0.40 / 1K tweets (UNVERIFIED, check apify.com/store) | 4 | 2 | Recurring per-fetch cost. Good as a Tier 2 fallback when RSSHub is down, not as primary. |
| X API v2 (Basic) | $100 / mo | 5 | 2 | Hard floor of $100/mo violates cost-optimize constraint; usable at ~10K reads/mo (UNVERIFIED). Reserve for if you ever need verified write access (which we don't — manual posting). |
| X API v2 (Pro) | ~$5,000 / mo (UNVERIFIED, anchor §1.2) | 5 | 2 | Out of scope. |
| Build-your-own with Playwright / Puppeteer | $5/mo VPS + dev time | 3 | 5 | High maintenance toil; ToS risk; you become the RSSHub maintainers, except for one user. RSSHub already does this and shares the maintenance with the world. |
| Browserless.io | ~$50/mo (UNVERIFIED) | 4 | 2 | Same reason — RSSHub abstracts this. |
| Feedbin / Inoreader (commercial RSS readers) | ~$5–10/mo | 2 | 1 | Reader-grade — not designed to emit structured events into a downstream pipeline. Possible storage sink, not an ingestion engine. |
| n8n self-hosted (RSS Trigger nodes) | $5/mo VPS | 5 | 3 | Excellent Tier 1 upgrade once flow gets complex. Overkill day 1 — a 100-line script is faster to write and debug. |

### Storage sink (where normalized items land)

| Option | Cost | Auto. | Effort | Notes |
|---|---|---|---|---|
| **Notion DB** *(primary)* | Free (Personal plan) | 5 | 2 | Human-readable review surface; official API; free tier has no row cap on databases (UNVERIFIED; primary source: notion.com/pricing); rate limit ~3 req/s. |
| Airtable | Free tier 1,000 rows / base (VERIFIED on airtable.com/pricing as of last check; re-verify) | 5 | 2 | 1K-row cap will fill in ~2 months at 30 sources × few items/day. Paid Team plan starts $20/seat/mo — too expensive vs. Notion. |
| Supabase free tier (Postgres) | Free 500 MB / 2 projects | 5 | 3 | Best long-term technical fit; SQL queries; row-level policies. Slight extra effort vs. Notion (need to build a viewer). Recommended Tier 1 upgrade. |
| SQLite on the VPS | $0 | 5 | 2 | Cheapest, fastest, but no built-in review UI. Pair with Datasette for browsing. Good if user is comfortable with CLI. |
| JSON files in a git repo | $0 | 4 | 2 | Auditable history, free hosting on GitHub. Loses query-ability; awkward for thousands of items. Fine for an archive layer, not the live sink. |
| Postgres self-hosted | $5/mo (same VPS) | 5 | 4 | Same VPS works; more ops overhead than Supabase. |

### Scheduler

| Option | Cost | Auto. | Effort | Notes |
|---|---|---|---|---|
| **`cron` on the VPS** *(primary)* | $0 | 5 | 1 | The boring, correct answer. POSIX, predictable, debuggable. |
| n8n schedule trigger | $0 self-host | 5 | 3 | Better when the flow has branching logic. |
| GitHub Actions cron | Free 2,000 min/mo (public repos unlimited; private 2K min/mo on Free per docs.github.com/billing) | 4 | 2 | Tempting because it's free, but minimum schedule is 5 min and runs are best-effort during high load (UNVERIFIED but a known caveat in GH Actions docs). Not great for predictable 30-min cadence. |
| Make.com schedule | Free 1,000 ops/mo | 4 | 1 | Ops budget burns fast at 30 sources × 48 polls/day = ~1,440 ops/day. Will exceed free tier in <1 day. |
| systemd timers | $0 | 5 | 2 | Slightly nicer than cron (better logs, dependencies). Use if you prefer systemd ergonomics. |

---

## Tool comparison table

| # | Tool / Path | Primary use | Cost / mo | Auto. (1-5) | Effort (1-5) | Verified? |
|---|---|---|---|---|---|---|
| 1 | RSSHub self-hosted (Docker) | Universal feed adapter (X, Bilibili, etc.) | $5 (VPS) | 5 | 3 | VERIFIED OSS (anchor claim #0) |
| 2 | RSSHub public instance | Same, free, unreliable | $0 | 5 | 1 | UNVERIFIED uptime |
| 3 | Nitter | X-only fallback | $0 self-host | 4 | 3 | UNVERIFIED — heavily rate-limited since 2023 |
| 4 | Apify Twitter scraper | X premium fallback | ~$5–30 burst | 4 | 2 | UNVERIFIED 2026 pricing |
| 5 | X API v2 Basic | X official | $100 | 5 | 2 | UNVERIFIED $100 (anchor §1.2) |
| 6 | Reddit `.rss` native | Reddit subs | $0 | 5 | 1 | VERIFIED (anchor claim #5) |
| 7 | arXiv RSS native | arXiv categories | $0 | 5 | 1 | VERIFIED (anchor claim #2) |
| 8 | YouTube channel RSS | YT channels | $0 | 5 | 1 | VERIFIED — `youtube.com/feeds/videos.xml?channel_id=...` is documented and stable (primary: support.google.com/youtube — UNVERIFIED exact doc URL, but the endpoint is widely used) |
| 9 | HF Daily Papers (scrape) | HF papers list | $0 | 4 | 3 | Page VERIFIED (anchor claim #1); no native RSS |
| 10 | HF Hub API | Trending models / datasets / spaces | $0 | 5 | 2 | UNVERIFIED but huggingface.co/docs/hub/api documents the endpoints |
| 11 | Substack `/feed` | Newsletter archives | $0 | 5 | 1 | UNVERIFIED per-newsletter; standard Substack pattern |
| 12 | Beehiiv RSS | Newsletter archives | $0 | 5 | 1 | UNVERIFIED per-newsletter |
| 13 | Kill the Newsletter | Email-to-RSS bridge | $0 | 4 | 2 | UNVERIFIED uptime; OSS at github.com/leafac/kill-the-newsletter |
| 14 | IMAP + parser (self-host) | Email-to-feed | $0 (existing inbox) | 3 | 4 | Build it yourself |
| 15 | GitHub trending (unofficial) | GH trending | $0 | 4 | 2 | UNVERIFIED — no official API; community endpoints like ghapi.huchen.dev (UNVERIFIED status); fallback: scrape `github.com/trending` |
| 16 | Hacker News Algolia API | HN search/top | $0 | 5 | 1 | UNVERIFIED but hn.algolia.com/api is documented and free (verify at hn.algolia.com/api) |
| 17 | Product Hunt API | PH launches | $0 (free tier with auth) | 4 | 3 | UNVERIFIED 2026 status; api.producthunt.com docs |
| 18 | Notion DB (sink) | Storage + review UI | $0 | 5 | 2 | UNVERIFIED row cap; primary: notion.com/pricing |
| 19 | Supabase (sink) | Postgres + auth + storage | $0 free / $25 Pro | 5 | 3 | UNVERIFIED 2026 free-tier limits; primary: supabase.com/pricing |
| 20 | SQLite (sink) | Local DB | $0 | 5 | 2 | Stable, well-documented |
| 21 | Airtable (sink) | Spreadsheet-DB | $0 free / $20+ | 5 | 2 | Free tier 1K rows / base (VERIFIED last check; re-verify) |
| 22 | cron (scheduler) | Polling | $0 | 5 | 1 | POSIX |
| 23 | n8n self-hosted | Visual flows + scheduler | $0 + $5 VPS | 5 | 3 | OSS, fair-code license |
| 24 | GH Actions cron | Free schedule | $0 | 4 | 2 | Best-effort delivery |

---

## Detailed implementation

### Sources catalog

#### A. X / Twitter accounts (top ~30)

Ingestion path for each: **RSSHub route** `http://<rsshub>/twitter/user/<handle>` (with self-host + auth token). Update cadence and follower bands are **UNVERIFIED** point-in-time estimates, included for prioritization only — the operative truth is the RSSHub feed.

| # | Handle | Type | Follower band (UNVERIFIED) | Signal:noise | Cadence | Screenshot risk |
|---|---|---|---|---|---|---|
| 1 | @OpenAI | Lab | >2M | High | Few/day | Low |
| 2 | @AnthropicAI | Lab | >1M | High | Few/day | Low |
| 3 | @GoogleDeepMind | Lab | >1M | High | Few/day | Low |
| 4 | @MetaAI | Lab | >1M | Medium-High | Few/day | Low |
| 5 | @MistralAI | Lab | >500K | High | Few/week | Low |
| 6 | @xai | Lab | >1M | Medium-High | Daily-ish | Medium (Grok marketing noise) |
| 7 | @grok | Product | >1M | Low | Constant | High (lots of jokes, low news density) |
| 8 | @huggingface | Lab/platform | >500K | High | Daily | Low |
| 9 | @StabilityAI | Lab | >500K | Medium | Few/week | Low |
| 10 | @cohere | Lab | >100K | Medium | Few/week | Low |
| 11 | @perplexity_ai | Product | >500K | Medium | Daily | Low |
| 12 | @sama | Person (CEO OpenAI) | >3M | Very high | Daily | Low |
| 13 | @karpathy | Person (researcher) | >1M | Very high | Few/week | Low |
| 14 | @ylecun | Person (Meta chief AI scientist) | >500K | High | Daily | Low |
| 15 | @demishassabis | Person (DeepMind CEO) | >300K | High | Few/week | Low |
| 16 | @gdb | Person (OpenAI Pres) | >300K | High | Few/week | Low |
| 17 | @ilyasut | Person (ex-OpenAI) | >300K | High | Rare | Low |
| 18 | @AndrewYNg | Person | >1M | High | Few/week | Low |
| 19 | @EthanMollick | Person (Wharton, applied AI) | >300K | High | Daily | Low |
| 20 | @DrJimFan | Person (Nvidia) | >200K | High | Daily | Low |
| 21 | @_akhaliq | Aggregator (HF Daily Papers) | >100K | Very high | Many/day | Low |
| 22 | @rohanpaul_ai | Aggregator (papers) | >100K | High | Many/day | Low |
| 23 | @nickadetc / @nickfloats | Aggregator | >300K | High | Many/day | Low |
| 24 | @minchoi | Aggregator | >300K | Medium-High | Many/day | Low |
| 25 | @rowancheung | Aggregator | >500K | Medium-High | Daily | Low |
| 26 | @mckaywrigley | Person/builder | >100K | High | Daily | Low |
| 27 | @shaunralston | Aggregator | UNVERIFIED | UNVERIFIED | Daily | Low |
| 28 | @AravSrinivas | Person (Perplexity CEO) | >300K | High | Daily | Low |
| 29 | @swyx | Person (Latent Space pod) | >100K | High | Daily | Low |
| 30 | @bindureddy | Person | >100K | Medium | Daily | Medium (hot takes) |

Operational note: poll only the top ~15 by signal:noise every 30 min. Poll the rest hourly. Total ~30 RSSHub fetches per cycle is well within a self-hosted instance's throughput.

#### B. Official company blogs / RSS

| Source | Endpoint | Cadence | Verified? |
|---|---|---|---|
| OpenAI blog | `https://openai.com/blog/rss.xml` | Few/week | UNVERIFIED — verify; older known URL `openai.com/news/rss.xml` |
| Anthropic news | `https://www.anthropic.com/news` (RSS at `/rss.xml` if present, else RSSHub `/anthropic/news`) | Few/week | UNVERIFIED |
| Google AI blog | `https://blog.google/technology/ai/rss/` | Few/week | UNVERIFIED |
| Google DeepMind blog | `https://deepmind.google/discover/blog/rss.xml` | Few/week | UNVERIFIED |
| Meta AI blog | `https://ai.meta.com/blog/rss/` | Few/week | UNVERIFIED |
| Mistral news | `https://mistral.ai/news/` (RSSHub fallback) | Few/week | UNVERIFIED |
| xAI news | `https://x.ai/blog` (RSSHub fallback) | Rare | UNVERIFIED |
| Hugging Face blog | `https://huggingface.co/blog/feed.xml` | Daily | UNVERIFIED but commonly used |
| Stability AI news | `https://stability.ai/news` (RSSHub) | Few/week | UNVERIFIED |
| Cohere blog | `https://cohere.com/blog/rss.xml` | Few/week | UNVERIFIED |
| Perplexity blog | `https://www.perplexity.ai/hub` (RSSHub) | Few/week | UNVERIFIED |
| Replicate blog | `https://replicate.com/blog/rss` | Few/week | UNVERIFIED |
| Together AI blog | `https://www.together.ai/blog` (RSSHub) | Few/week | UNVERIFIED |

Action: per anchor §7.4, treat each URL above as a hypothesis until you `curl` it and confirm 200 + RSS/Atom XML. Mark the live ones in a YAML source list.

#### C. arXiv (VERIFIED — anchor claim #2)

- `cs.AI` — `https://rss.arxiv.org/rss/cs.AI` (also `/atom/cs.AI`) — VERIFIED HTTP 200, RSS 2.0.
- `cs.CL` (Computation and Language) — `https://rss.arxiv.org/rss/cs.CL`.
- `cs.LG` (Machine Learning) — `https://rss.arxiv.org/rss/cs.LG`.
- `cs.CV` (Computer Vision) — `https://rss.arxiv.org/rss/cs.CV`.
- `stat.ML` — `https://rss.arxiv.org/rss/stat.ML`.

Cadence: daily, midnight ET, skips weekends (anchor verified). No auth. Rate-limit guidance from info.arxiv.org: be polite, don't re-fetch faster than 3-second intervals, single-threaded — well within a 30-min cron loop's needs.

#### D. Hugging Face

- **Daily Papers** — `https://huggingface.co/papers` (no native RSS, must scrape; anchor claim #1 VERIFIED). Use a small Python/Node scraper with `httpx`/`fetch` + `cheerio`/`BeautifulSoup`; selector targets the `<article>` cards with paper title + authors + arxiv link. RSSHub also has a `/huggingface/daily-papers` route — UNVERIFIED but if it works that's the preferred path (one less custom scraper).
- **Trending models** — `https://huggingface.co/api/models?sort=trendingScore&direction=-1&limit=50` (UNVERIFIED exact param names; primary: huggingface.co/docs/hub/api).
- **Trending datasets** — `https://huggingface.co/api/datasets?sort=trendingScore&direction=-1&limit=50`.
- **Spaces** — `https://huggingface.co/api/spaces?sort=trendingScore&direction=-1&limit=50`.

Free, unauthenticated for read endpoints; rate limits exist but generous for hourly polling.

#### E. Reddit (VERIFIED — anchor claim #5)

Pattern: `https://www.reddit.com/r/<sub>/.rss` returns Atom XML. No auth. Rate limit ~100 req per IP per rolling window (UNVERIFIED exact number; widely cited). Set a custom `User-Agent: ai-news-shorts-ingest/0.1 by <reddit-username>` to avoid 429s.

| Sub | URL |
|---|---|
| LocalLLaMA | `https://www.reddit.com/r/LocalLLaMA/.rss` (verified) |
| MachineLearning | `https://www.reddit.com/r/MachineLearning/.rss` |
| singularity | `https://www.reddit.com/r/singularity/.rss` |
| OpenAI | `https://www.reddit.com/r/OpenAI/.rss` |
| ClaudeAI | `https://www.reddit.com/r/ClaudeAI/.rss` |
| AnthropicAI | `https://www.reddit.com/r/AnthropicAI/.rss` (UNVERIFIED — sub may be named differently) |
| StableDiffusion | `https://www.reddit.com/r/StableDiffusion/.rss` |
| ArtificialIntelligence | `https://www.reddit.com/r/ArtificialIntelligence/.rss` |

Use `/top/.rss?t=day` instead of `/.rss` if you only want top-of-day items.

#### F. Newsletters

Two paths:

1. **Native RSS** where the newsletter exposes one. Substack: `<name>.substack.com/feed`. Beehiiv: typically `<domain>/feed`. Try and verify per newsletter.
2. **Email-to-feed bridge** (Kill the Newsletter, OSS at github.com/leafac/kill-the-newsletter — UNVERIFIED 2026 status) for those without a public archive RSS. You forward the daily email to a unique alias, the bridge produces an RSS feed.

| Newsletter | Likely path | Verified? |
|---|---|---|
| TLDR AI | `tldr.tech/ai/rss` (UNVERIFIED) or email bridge | Page VERIFIED (anchor); RSS UNVERIFIED |
| The Rundown AI | RSS unlikely; email bridge | Page VERIFIED (anchor); RSS UNVERIFIED |
| Ben's Bites | `bensbites.beehiiv.com/feed` (UNVERIFIED) | UNVERIFIED |
| Last Week in AI | substack-style RSS | UNVERIFIED |
| Import AI (Jack Clark) | `importai.substack.com/feed` | UNVERIFIED |
| The Batch (deeplearning.ai) | `deeplearning.ai/the-batch` (RSSHub) | UNVERIFIED |
| Superhuman AI | email bridge | UNVERIFIED |
| Smol AI News | `news.smol.ai/feed` (UNVERIFIED) | UNVERIFIED |
| AI Breakfast | substack | UNVERIFIED |
| The Neuron | beehiiv | UNVERIFIED |

#### G. Podcasts (transcript-friendly)

Podcast RSS itself is universal (every podcast has one for distribution). For transcripts, the RSS doesn't include them; supplemental sources:

| Podcast | RSS feed (UNVERIFIED) | Transcript source |
|---|---|---|
| Lex Fridman Podcast | lexfridman.com/feed/podcast/ | lexfridman.com/<guest>/transcript |
| Latent Space (swyx) | latent.space/feed | own site posts |
| No Priors | nopriors.com/feed | YouTube auto-captions |
| Cognitive Revolution | cognitiverevolution.ai/feed | YT auto-captions |
| AI Daily Brief | nathanlabenz.substack.com/feed (UNVERIFIED) | YT auto-captions |

Transcripts are out of scope for this layer — capture the RSS item (title + show notes), let the drafting layer pull transcripts on demand.

#### H. YouTube channels (RSS)

URL pattern: `https://www.youtube.com/feeds/videos.xml?channel_id=<UC...>`. Channel ID is the `UC...` string from `youtube.com/channel/<id>` or `View Page Source` of a `@handle` URL.

| Channel | UC ID | Notes |
|---|---|---|
| AI Explained | UCNJ1Ymd5yFuUPtn21xtRbbw (UNVERIFIED — re-fetch from page source) | Long-form analysis |
| Two Minute Papers | UCbfYPyITQ-7l4upoX8nvctg (UNVERIFIED) | Paper summaries |
| Matt Wolfe | UChpleBmo18P08aKCIgti38g (UNVERIFIED) | News roundups |
| Wes Roth | UCqcbQf6yw5KzRoDDcZ_wBSw (UNVERIFIED) | News roundups |
| Yannic Kilcher | UCZHmQk67mSJgfCCTn7xBfew (UNVERIFIED) | Paper deep dives |
| AI News Daily | UNVERIFIED | UNVERIFIED |

Action: confirm each `UC...` by viewing the channel's source HTML; channel-handle URLs (e.g. `youtube.com/@MattWolfe`) don't directly map to channel_id without inspection.

#### I. GitHub trending (AI repos)

No official API (UNVERIFIED — github.com/trending is HTML-only). Two paths:

1. Community endpoints like `https://github-trending-api.de.a9sapp.eu/repositories?language=python` (UNVERIFIED status). Risk: third-party uptime.
2. Scrape `https://github.com/trending/python?since=daily` daily — selectors: `<article class="Box-row">`. Filter results client-side for AI keywords (transformer, llm, agent, rag, diffusion, etc.).

#### J. Product Hunt

`https://api.producthunt.com/v2/api/graphql` — GraphQL, requires OAuth client (free for reads, UNVERIFIED 2026 status). Filter by topic: `artificial-intelligence`. Lower priority than the news sources above; once-a-day poll is enough.

#### K. Hacker News

Algolia API: `https://hn.algolia.com/api/v1/search?tags=front_page&query=AI` and `?query=LLM`, etc. Free, no auth, no rate-limit issues at solo-operator scale.

---

### Ingestion mechanisms — deeper notes

#### RSSHub (primary)

- **Self-host vs public:** public instance `rsshub.app` has tightened rate limits and Twitter throttling (UNVERIFIED 2026 specifics). Self-host removes the throttle but you own the maintenance. For our cadence (30 sources × every 30 min ≈ 1,440 fetches/day), self-host is the only sane choice.
- **Docker setup:** the official compose at github.com/DIYgod/RSSHub/blob/master/docker-compose.yml gets you RSSHub + Redis in one `docker compose up -d`.
- **Caching:** `CACHE_TYPE=redis`, `CACHE_EXPIRE=600` (10 min). Means you can poll the same route every 30 min without re-hammering upstream.
- **Twitter routes:** require `TWITTER_AUTH_TOKEN` cookie (UNVERIFIED — RSSHub Twitter docs change frequently; consult `docs.rsshub.app/routes/social-media#twitter`). Provide a burner X account's auth cookie. Plan for monthly maintenance per anchor §7.4 risk #2.
- **Route discovery:** install the **RSSHub-Radar** browser extension (Chrome/Firefox) — it auto-detects RSSHub-supported routes on whatever page you're viewing.

#### Nitter

UNVERIFIED — most public Nitter instances were rate-limited by X starting 2023; the project's official instance shut down in 2024. Self-hosting requires guest-account tokens which X has been progressively closing. Treat Nitter as **not a viable 2026 path**; mention only as "if RSSHub Twitter routes break and you need a same-day fallback, try Nitter, but expect it to also be broken."

#### X API v2

UNVERIFIED at price point — anchor cites $100/mo Basic and $5,000/mo Pro (anchor §1.2). Free tier (Essential, "Free") is write-only or near-write-only; reads are essentially zero. Basic gives 10,000 reads/mo (UNVERIFIED). Reserve as a Tier 2 fallback for the highest-priority handles only (e.g. only @sama, @karpathy, @AnthropicAI).

#### Apify

UNVERIFIED 2026 pricing. Twitter scraper actor on apify.com/store — pay-per-run, typical cost cited around $0.40 / 1K tweets (UNVERIFIED). Good as an emergency fallback when RSSHub routes break and you need to keep the pipeline alive for a day or two.

#### Browserless / Puppeteer / Playwright (build-your-own)

Cost: $5/mo for the VPS we already have. Effort: high — you become the maintainer. ToS risk: same as any scraper. **Reject for ingestion-engine role; accept only for the screenshot rendering layer downstream where Playwright is the standard tool.**

#### Reddit `.rss` native

VERIFIED. Free, no auth, ~100 req/IP/window. Always set a descriptive User-Agent.

#### arXiv RSS native

VERIFIED. Free, no auth. ~3-second polite-poll guidance.

#### Hugging Face API

Free for read endpoints. Auth optional (token raises rate limits). For our cadence, unauthenticated is fine.

#### YouTube channel RSS

`https://www.youtube.com/feeds/videos.xml?channel_id=<UC...>`. Free, no auth, returns Atom. Returns latest ~15 videos. Stable for many years (UNVERIFIED long-term commitment from Google but de-facto stable).

#### GitHub trending

No official API. Either scrape or use a community proxy. Free.

---

### Storage / normalization

**Schema (final, for the sink table `items`):**

```
id              text  PK   sha256(canonical_url) where url is reliable;
                            else sha256(source||source_handle||posted_at||title)
source          text       enum: x, rss, reddit, arxiv, hf_papers, hf_models,
                            yt, gh_trending, hn, ph, newsletter
source_handle   text       e.g. "@sama", "r/LocalLLaMA", "cs.AI"
url             text       canonical permalink, https, no utm_*/ref_* tracking params
title           text       <= 280 chars
body            text       full text where the feed includes it; else null
author          text       null OK
posted_at       timestamptz
ingested_at     timestamptz  default now()
raw_payload     jsonb      original feed entry, for forensics
embeddings      vector     null at this layer
score           float      null at this layer
status          text       default 'raw'
tags            text[]     [] at this layer
```

**Deduplication:**

1. **Primary:** `id` PK on `sha256(url)` rejects exact-URL re-ingests.
2. **Secondary:** before insert, check `(source_handle, posted_at, substr(title, 1, 100))` for soft duplicates (e.g. same tweet syndicated through two RSSHub instances with different URL formats).
3. **Tertiary (downstream, not at this layer):** the filter/rank layer can compare embeddings of new items against the last 7 days of items and flag near-duplicates (e.g. when 5 newsletters all summarize the same OpenAI announcement).

**Sink choice:**

- **Notion DB (primary):** create one database `Items`. Properties map 1:1 to the schema. Use the official Notion API (`@notionhq/client` or `notion-client` Python). Free. Human review-friendly.
- **Tier 1 upgrade (Supabase):** when Notion's UI gets cluttered (~few thousand items), migrate to Supabase Postgres. Same VPS can host a tiny Next.js admin viewer.
- **Tier 0 underneath (always):** mirror everything as JSON-Lines files in `/var/lib/ai-news-shorts/items/YYYY-MM-DD.jsonl` on the VPS. Costs nothing, gives you a forensic archive that survives any sink corruption.

---

### Scheduling

**Choice:** plain `cron` on the VPS, every 30 min for high-priority sources, every 2 h for low-priority (newsletters, GitHub trending, Product Hunt). `crontab -e`:

```
*/30 * * * * /usr/local/bin/ai-news-ingest --tier=hot   >> /var/log/ai-news-ingest.log 2>&1
0    */2 * * * /usr/local/bin/ai-news-ingest --tier=warm >> /var/log/ai-news-ingest.log 2>&1
30   3 * * *  /usr/local/bin/ai-news-ingest --tier=cold >> /var/log/ai-news-ingest.log 2>&1
```

Tier mapping: `hot` = top 15 X handles + arXiv + r/LocalLLaMA + HF Daily Papers. `warm` = remaining X handles + Reddit subs + YT channels + company blogs. `cold` = newsletters, GitHub trending, Product Hunt, HN.

**Trade-offs (freshness vs. cost):**

| Cadence | Hot tier load | Cost | Worth it? |
|---|---|---|---|
| Every 5 min | 12× higher | Same VPS handles it | Overkill for solo, manual posting |
| Every 30 min | Baseline | $5/mo | Recommended |
| Every 2 h | 4× lower | $5/mo | Misses time-sensitive launches |

---

### Failure modes and resilience

1. **RSSHub instance down (Docker crash, OOM, route bug):**
   - Detection: cron script checks RSSHub `/healthz` (UNVERIFIED — RSSHub may not expose this; otherwise hit any known-good route and check 200). On 5xx for >2 cycles, alert.
   - Mitigation: same script, on RSSHub failure, falls through to (a) public RSSHub instance, (b) for X specifically, falls through to Apify if budget set. Critically, never block on a single down source — log and continue.
2. **Source rate-limits us (Reddit 429, arXiv "be polite" 503):**
   - Backoff: exponential, base 30 s, cap 30 min, with jitter. On three consecutive failures, mark source `disabled-until=now()+1h` in a small SQLite control table.
3. **X API / RSSHub Twitter route changes:**
   - Abstraction: every X fetch goes through a `fetchTweetsByHandle(handle)` function. Three implementations: `rsshub`, `apify`, `xapi`. Selected by env var. Monthly maintenance is replacing the implementation, not the call site.
4. **DMCA / takedown after we ingested a screenshot-targeted X post:**
   - We don't render at this layer. But: store the tweet ID and re-fetch at draft-time. If the tweet 404s, the drafting layer drops it. Add `posted_at_url_alive` boolean to `items` table; cron re-checks status of items in `status=raw` daily.
5. **Notion API down:**
   - Mitigation: JSON-Lines mirror is the source of truth. A backfill script can replay any missing day into Notion when it recovers.
6. **VPS outage:**
   - Mitigation: nightly `restic` backup of `/var/lib/ai-news-shorts/` + RSSHub Redis dump to an off-host S3-compatible bucket (Backblaze B2 free 10 GB, UNVERIFIED 2026 limits).
7. **Source disappears entirely (newsletter folds, channel deleted):**
   - Mitigation: per-source last-success timestamp; alert at >7 days stale; manually reroute or remove.

---

## Concrete code/config snippets

### `docker-compose.yml` (RSSHub + Redis)

```yaml
services:
  rsshub:
    image: diygod/rsshub:latest
    restart: unless-stopped
    ports:
      - "127.0.0.1:1200:1200"     # bind to localhost; reverse-proxy via Caddy/nginx if remote
    environment:
      NODE_ENV: production
      CACHE_TYPE: redis
      REDIS_URL: redis://redis:6379/
      CACHE_EXPIRE: "600"
      REQUEST_RETRY: "2"
      # X / Twitter — UNVERIFIED variable name; RSSHub docs are source of truth
      TWITTER_AUTH_TOKEN: "${TWITTER_AUTH_TOKEN}"
    depends_on:
      - redis

  redis:
    image: redis:alpine
    restart: unless-stopped
    volumes:
      - redis-data:/data

volumes:
  redis-data:
```

Bring up: `docker compose up -d`. Smoke test: `curl http://localhost:1200/github/trending/daily/javascript` should return Atom XML.

### Source list (`sources.yaml`)

```yaml
hot:
  - {source: arxiv,    handle: cs.AI,         url: "https://rss.arxiv.org/rss/cs.AI"}
  - {source: arxiv,    handle: cs.CL,         url: "https://rss.arxiv.org/rss/cs.CL"}
  - {source: reddit,   handle: r/LocalLLaMA,  url: "https://www.reddit.com/r/LocalLLaMA/.rss"}
  - {source: x,        handle: "@sama",       url: "http://localhost:1200/twitter/user/sama"}
  - {source: x,        handle: "@karpathy",   url: "http://localhost:1200/twitter/user/karpathy"}
  - {source: x,        handle: "@AnthropicAI",url: "http://localhost:1200/twitter/user/AnthropicAI"}
  - {source: hf_papers,handle: "daily",       url: "https://huggingface.co/papers"}
warm:
  - {source: rss,      handle: "OpenAI blog", url: "https://openai.com/blog/rss.xml"}
  - {source: rss,      handle: "Anthropic news", url: "https://www.anthropic.com/news/rss.xml"}
  - {source: yt,       handle: "AI Explained", url: "https://www.youtube.com/feeds/videos.xml?channel_id=UC..."}
cold:
  - {source: newsletter, handle: "Import AI", url: "https://importai.substack.com/feed"}
  - {source: hn,       handle: "front_page",  url: "https://hn.algolia.com/api/v1/search?tags=front_page&query=AI"}
```

### Python ingestion sketch (`ai_news_ingest.py`)

```python
# Minimal, single-file. ~120 lines in production.
import argparse, hashlib, json, os, sys, time
from datetime import datetime, timezone
import httpx, feedparser, yaml
from notion_client import Client

NOTION = Client(auth=os.environ["NOTION_TOKEN"])
DB_ID = os.environ["NOTION_DB_ID"]
ARCHIVE = "/var/lib/ai-news-shorts/items"
UA = "ai-news-shorts-ingest/0.1 (+contact: you@example.com)"

def canon(url: str) -> str:
    # strip utm_*, ref_*, fbclid; lowercase host; drop trailing /
    from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode
    p = urlparse(url)
    q = [(k, v) for k, v in parse_qsl(p.query)
         if not (k.startswith("utm_") or k in {"ref", "ref_src", "fbclid"})]
    return urlunparse(p._replace(netloc=p.netloc.lower(),
                                 query=urlencode(q),
                                 path=p.path.rstrip("/")))

def make_id(url, source, handle, posted, title):
    if url:
        return hashlib.sha256(canon(url).encode()).hexdigest()
    return hashlib.sha256(f"{source}|{handle}|{posted}|{title}".encode()).hexdigest()

def fetch(s, src):
    # arXiv / Reddit / RSSHub / Substack all parse via feedparser
    r = httpx.get(src["url"], headers={"User-Agent": UA}, timeout=30, follow_redirects=True)
    r.raise_for_status()
    feed = feedparser.parse(r.text)
    out = []
    for e in feed.entries:
        url = canon(getattr(e, "link", None) or "")
        title = (getattr(e, "title", "") or "")[:280]
        body = getattr(e, "summary", None)
        posted = getattr(e, "published", None) or getattr(e, "updated", None) \
                 or datetime.now(timezone.utc).isoformat()
        item = {
            "id": make_id(url, src["source"], src["handle"], posted, title),
            "source": src["source"], "source_handle": src["handle"],
            "url": url, "title": title, "body": body,
            "author": getattr(e, "author", None),
            "posted_at": posted,
            "ingested_at": datetime.now(timezone.utc).isoformat(),
            "raw_payload": json.dumps(e.__dict__, default=str)[:32_000],
            "status": "raw", "tags": [],
        }
        out.append(item)
    return out

def archive(items):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    os.makedirs(ARCHIVE, exist_ok=True)
    with open(f"{ARCHIVE}/{today}.jsonl", "a") as f:
        for it in items:
            f.write(json.dumps(it) + "\n")

def upsert_notion(item):
    # Idempotent via id. Real impl queries by id property and skips if exists.
    NOTION.pages.create(parent={"database_id": DB_ID}, properties={
        "id": {"title": [{"text": {"content": item["id"][:64]}}]},
        "source": {"select": {"name": item["source"]}},
        "handle": {"rich_text": [{"text": {"content": item["source_handle"]}}]},
        "url": {"url": item["url"] or None},
        "title_text": {"rich_text": [{"text": {"content": item["title"]}}]},
        "posted_at": {"date": {"start": item["posted_at"]}},
        "status": {"select": {"name": "raw"}},
    })

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tier", default="hot")
    args = ap.parse_args()
    sources = yaml.safe_load(open("sources.yaml"))[args.tier]
    with httpx.Client() as s:
        for src in sources:
            try:
                items = fetch(s, src)
                archive(items)
                for it in items:
                    try: upsert_notion(it)
                    except Exception as ex: print(f"notion fail {it['id']}: {ex}", file=sys.stderr)
                print(f"{src['handle']}: {len(items)} items")
            except Exception as ex:
                print(f"FETCH FAIL {src['handle']}: {ex}", file=sys.stderr)
            time.sleep(3)  # be polite

if __name__ == "__main__":
    main()
```

### n8n flow JSON sketch (Tier 1 upgrade — RSS → dedup → Notion)

```jsonc
{
  "name": "AI News Ingest (RSS → Notion)",
  "nodes": [
    { "name": "Cron",         "type": "n8n-nodes-base.cron",
      "parameters": {"triggerTimes": {"item":[{"mode":"everyX","value":30,"unit":"minutes"}]}}},
    { "name": "Sources",      "type": "n8n-nodes-base.code",
      "parameters": {"jsCode": "return [{json:{url:'https://rss.arxiv.org/rss/cs.AI',source:'arxiv',handle:'cs.AI'}}, /* … */];"}},
    { "name": "RSS Feed",     "type": "n8n-nodes-base.rssFeedRead",
      "parameters": {"url":"={{$json.url}}"}},
    { "name": "Normalize",    "type": "n8n-nodes-base.code",
      "parameters": {"jsCode": "/* compute id = sha256(canonURL); map fields */"}},
    { "name": "Dedup (Notion query)", "type": "n8n-nodes-base.notion",
      "parameters": {"resource":"databasePage","operation":"getAll",
                     "filters":{"property":"id","equals":"={{$json.id}}"}}},
    { "name": "If exists",    "type": "n8n-nodes-base.if",
      "parameters": {"conditions":{"number":[{"value1":"={{$items('Dedup').length}}","operation":"equal","value2":0}]}}},
    { "name": "Notion Create","type": "n8n-nodes-base.notion",
      "parameters": {"resource":"databasePage","operation":"create",
                     "databaseId":"={{$env.NOTION_DB_ID}}", "properties":{ /* schema */ }}}
  ],
  "connections": { /* Cron → Sources → RSS Feed → Normalize → Dedup → If exists (true) → Notion Create */ }
}
```

### arXiv polling stand-alone (Node.js)

```js
import Parser from "rss-parser";
import { createHash } from "crypto";

const FEEDS = ["cs.AI","cs.CL","cs.LG","cs.CV"]
  .map(c => ({ source:"arxiv", handle:c, url:`https://rss.arxiv.org/rss/${c}` }));
const p = new Parser({ headers: { "User-Agent": "ai-news-shorts/0.1" } });

for (const f of FEEDS) {
  const feed = await p.parseURL(f.url);
  for (const e of feed.items) {
    const id = createHash("sha256").update(e.link).digest("hex");
    // upsert {id, source:f.source, handle:f.handle, url:e.link, title:e.title,
    //         body:e.contentSnippet, posted_at:e.isoDate, raw:JSON.stringify(e)}
  }
}
```

---

## Cost ladder (Tier 0 / Tier 1 / Tier 2)

| Tier | Monthly cost | What you get | When to upgrade |
|---|---|---|---|
| **Tier 0 — local-only** | **$0** | Public RSSHub instance + native RSS (Reddit, arXiv, YT, HF Hub API, HN Algolia) + cron on your laptop + JSON-Lines files in a git repo. No Notion, no VPS. | Day 0 prototype. Upgrade as soon as you want polling to keep happening when laptop sleeps — i.e. day 2. |
| **Tier 1 — recommended baseline** | **~$5–6** | 1× Hetzner CPX11 (€4.51) running RSSHub + Redis + cron + ingest script; Notion DB free; JSON-Lines mirror on VPS; off-VPS backup to Backblaze B2 free tier. Covers all 30 sources at 30-min hot cadence. | This is the recommended start. Upgrade when Notion gets unwieldy (~couple thousand rows) or when X scraping breaks too often. |
| **Tier 2 — resilient** | **~$30–60** | Tier 1 + Apify burst budget (~$10–25/mo) for X fallback when RSSHub Twitter routes break + Supabase Pro ($25) for Postgres + light Postgres → Notion sync for review UI + n8n self-hosted for visual flows. | When you're producing 5+ posts/day and can't afford a 24-hour X-source outage. |
| **Tier 3 — official** | **~$130–170** | Tier 2 + X API v2 Basic ($100, UNVERIFIED price) for 1st-class X reads on the top 15 handles. RSSHub becomes the fallback. | When you're at 10K+ followers and ingestion uptime is monetizable. Probably never for a solo manual-posting operator. |

For the user's solo, manual-posting context, **Tier 1 is the right home for at least the first 6 months.**

---

## Decision matrix

For each major decision in this layer, the recommendation and the runner-ups:

| Decision | Pick | Runner-up | Skip |
|---|---|---|---|
| Universal feed adapter | Self-hosted RSSHub | n8n with RSS nodes (Tier 1) | Public RSSHub (unreliable), Nitter (broken), Apify (cost) |
| X path | RSSHub `/twitter/user/<handle>` | Apify burst | X API v2 (cost), Nitter (broken) |
| Reddit | Native `.rss` | RSSHub `/reddit/...` | Reddit official API (rate-limited, OAuth ceremony) |
| arXiv | Native RSS | OAI-PMH | RSSHub (no benefit) |
| HF Daily Papers | Custom scraper or RSSHub `/huggingface/daily-papers` | n8n HTML extract node | HF Hub API (different content) |
| Newsletters | Native RSS where exists; Kill the Newsletter bridge otherwise | Forwarding rule + IMAP parser (DIY) | Manual paste |
| YouTube channels | Native channel RSS | YT Data API (1 unit/list call but 100/day ceiling) | Scraping channel page |
| GitHub trending | Scrape + filter | Community proxy API | Build a fork-tracker |
| HN | Algolia API | RSS (less expressive) | Scrape |
| Storage sink | Notion DB | Supabase (Tier 1) | Airtable (1K row cap), JSON-only (no UI) |
| Scheduler | cron | n8n schedule trigger | GH Actions cron (best-effort), Make.com (ops budget) |
| Backup | Backblaze B2 free | S3 Glacier | None |
| Hosting | Hetzner CPX11 | DigitalOcean $6 droplet, Oracle Free Tier ARM | AWS Lightsail (more expensive) |

---

## Failure modes and mitigations

| # | Failure | Detection | Mitigation | Recovery time |
|---|---|---|---|---|
| 1 | RSSHub Twitter route breaks (anchor §7.4 risk #2) | Cron alert on 0 X items in 4 consecutive cycles | Pin to last-known-good RSSHub commit; if upstream is broken too, fall through to Apify for hot-tier handles only | 1–24 h |
| 2 | RSSHub instance crashes | Docker `restart: unless-stopped` + healthcheck cron | Auto-restart; alert on 3 consecutive failures | <5 min |
| 3 | Source rate-limits us | HTTP 429/503 | Per-source disable for 1 h, exponential backoff, polite User-Agent | 1 h |
| 4 | Notion API outage | Notion 5xx on upsert | Fall back to JSON-Lines only; replay queue on recovery | hours |
| 5 | Notion row count ceiling | Hits soft limit | Migrate to Supabase (Tier 1) | 1 day migration |
| 6 | Tweet deleted post-ingest (DMCA / user delete) | Daily re-check of `status=raw` items | Drop from drafting queue; never render a 404'd source | next-day |
| 7 | VPS outage | Cron stops | Backup nightly to B2; `restic restore` to a fresh Hetzner box | 1–4 h |
| 8 | Source drift (newsletter changes RSS URL) | Per-source last-success > 7 days | Manual re-discovery via RSSHub-Radar; update sources.yaml | 1 h |
| 9 | Dedup miss (same story, different URL across sources) | Manual review surface in Notion | Downstream filter/rank does embedding-similarity dedup | next pipeline cycle |
| 10 | YT auto-content rules retroactively flag a source | YT side, not ingestion | Tag source as "screenshot-only-with-commentary" in source list metadata; drafting layer reads tag | n/a (policy) |

---

## Open questions

1. **RSSHub Twitter `TWITTER_AUTH_TOKEN` semantics in 2026.** UNVERIFIED — last reliable docs from 2024-2025 era required a logged-in cookie; the variable name and required cookies have changed multiple times. Action: read `docs.rsshub.app/routes/social-media#twitter` immediately before deploy.
2. **HF Daily Papers RSSHub route stability.** UNVERIFIED — if `/huggingface/daily-papers` exists and works, prefer it; if not, the custom scraper is small enough to maintain.
3. **Notion DB row ceiling.** Free plan UNVERIFIED for "max items per database." Anchor digest open question #10 raises the same concern; consider Supabase from day 1 if it makes you nervous.
4. **Reddit User-Agent enforcement.** Reddit periodically tightens 429 behavior on default UAs; a personal UA + `<reddit-username>` is recommended but the exact policy in 2026 is UNVERIFIED.
5. **Newsletter RSS coverage.** Per anchor digest open question #5, the canonical inbox-parse pipeline for TLDR AI / Rundown AI is unspecified. Recommendation: use Kill the Newsletter for those two specifically; everything else, try Substack/Beehiiv `/feed` first.
6. **GitHub trending API stability.** No official endpoint; community proxies come and go. Worth periodically checking github.com/blog for any official trending API announcement.
7. **YouTube channel RSS limits.** Returns latest ~15 videos; if a channel posts >15/day (unlikely for AI-news category), you'd miss items. UNVERIFIED whether there's a `?max-results` parameter.
8. **HF Hub API rate limits unauthenticated.** UNVERIFIED — at our cadence it's not been an issue in past deployments, but worth confirming before scaling polling.
9. **Apify burst-budget guardrails.** If we keep Apify on standby, we need a hard `MAX_RUNS_PER_DAY` env var so a stuck retry loop can't drain $100 overnight. Implementation detail for the script.
10. **Should `posted_at_url_alive` re-check cadence be daily or weekly?** Tradeoff: daily is more current but adds 1 fetch per `status=raw` item per day. Recommendation: daily, capped at last 7 days of raw items — matches anchor §7.4 risk #6 mitigation.

---

**Recommended starting choice (single-line summary):** Start with self-hosted RSSHub + Redis on a Hetzner CPX11 (€4.51 / mo), native RSS for arXiv + Reddit + YouTube channels + HN Algolia, custom scrape for HF Daily Papers, Notion DB as the storage sink and review surface, cron on the same VPS for scheduling, JSON-Lines daily archive on disk for forensics — total ≈ €5/mo, gets you 30+ sources at 30-min freshness with one process to monitor.

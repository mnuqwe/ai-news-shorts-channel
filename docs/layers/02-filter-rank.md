# Filter & Rank Layer
> Layer: 02-filter-rank | Project: ai-news-shorts | Last updated: 2026-06-06

> ⚠️ **Design-era spec — the as-built filter/rank looks different.** There is **no n8n, MiniLM, SQLite, or Claude Haiku ranker** in code. The live system uses two real mechanisms: (1) a **Claude Sonnet 4.5 niche-relevance judge** (`scripts/pipeline/relevance.py`, gated by `channel.yaml`) blended with engagement, and a **per-item template soft-rank** (`scripts/pipeline/ranking.py`); item selection is **manual multi-select** in the TUI. (2) The legacy deterministic prefilter (`scripts/prefilter.py`, token-Jaccard dedup, no embeddings) feeds the one-shot batch path. See [`../architecture/AS-BUILT.md`](../architecture/AS-BUILT.md) §7.

> **LLM choice — Claude Code subscription instead of API.** The user has a paid Claude Code subscription. The "Claude Haiku via Anthropic API ~$1.50/mo" line below is **superseded** for the personal-project tier — run the ranking prompt as a Claude Code slash command (`/rank-today`) at $0 marginal LLM cost, with Sonnet quality (better than Haiku at this task). The prompt structure, JSON schema, and dedup logic in this doc are unchanged; only the invocation mechanism changes. See [`../operations/claude-code-as-llm.md`](../operations/claude-code-as-llm.md). The Haiku-via-API path remains the **fallback** for unattended/cron operation.

## Purpose

This layer is the **decision bottleneck** of the pipeline. The Ingestion layer produces a noisy firehose — easily 200–1000 raw items/day across arXiv, HF Daily Papers, Reddit, X handles via RSSHub, and newsletter inbox parses. Filter & Rank reduces that to **1–3 publish-worthy items/day** that meet four hard criteria simultaneously:

1. **Fresh** — typically posted in the last 24h, so the Reel/Short doesn't ship stale news.
2. **Authoritative** — sourced from labs, top researchers, or curated aggregators rather than random replies.
3. **Visually narrate-able** — has a screenshot-worthy core (chart, benchmark table, model release tweet, demo clip frame).
4. **Original-commentary-able** — the user can plausibly add a "meaningful difference" voiceover (the YT Inauthentic Content rule, anchor §3 claim #9, is binding architecture).

The output of this layer is a **ranked, deduplicated, human-approval-ready short list** — not a finished post. Authoring (screenshot capture, caption draft, voiceover seed) happens downstream. The single most important architectural commitment in this layer is: **the LLM does not act unilaterally**. It scores and explains; a Notion/Airtable/Telegram approval gate then converts a score into a "yes, render this." That gate is non-negotiable for a solo operator who cannot afford a YPP strike.

## Inputs / Outputs (contract)

**Input:** A continuous stream of normalized items from the Ingestion layer. Canonical schema (subset of fields actually used by this layer):

```json
{
  "id": "sha256(url + canonical_text)",
  "source_type": "x | reddit | arxiv | hf_papers | newsletter",
  "source_handle": "OpenAI | r/LocalLLaMA | cs.AI | tldr.tech | ...",
  "source_authority_tier": 1,             // 1=lab/top-researcher, 2=aggregator, 3=community, 4=arxiv-raw
  "url": "https://x.com/OpenAI/status/...",
  "fetched_at": "2026-06-06T08:14:22Z",
  "posted_at": "2026-06-06T07:55:01Z",
  "text": "We're releasing GPT-5.5...",
  "media": [{"type": "image", "url": "..."}],
  "engagement": {"likes": 12400, "reposts": 1800, "replies": 220, "score": null},
  "raw_payload": { ... }
}
```

**Output:** A queue of approved candidates ready for the Authoring layer:

```json
{
  "id": "...",
  "score": 8.7,
  "reason": "First major-lab release of the week; clean benchmark chart; visual-friendly.",
  "suggested_format": "single_screenshot | carousel_3 | talking_head",
  "originality_angle": "Compare new MMLU score to GPT-5 baseline; my read is X.",
  "recommended_commentary_seed": "Quick take: this is bigger than the headline number...",
  "approved_by": "user | auto-bypass-disabled",
  "approved_at": "2026-06-06T09:11:00Z",
  "queue_status": "ready_for_render"
}
```

The contract is that **everything past this layer assumes user-blessed input**. No downstream component re-litigates "should we post this." That separation lets us run the LLM at low cost and lean on cheap human review as the safety net.

## Recommended primary stack

**The recommendation:** n8n self-hosted (same VPS as RSSHub) → SQLite hot store with `sentence-transformers/all-MiniLM-L6-v2` embeddings → Claude Haiku 3.5 for LLM ranking via batched calls → Notion database approval view. Total monthly cost on top of the existing $5 VPS: **~$1–2/month** in LLM spend at 200 items/day post-filter.

Why this combination wins for the brief:

- **n8n** (apache-2.0-derivative fair-code, self-hostable, [n8n.io/pricing](https://n8n.io/pricing)) gives a visual node graph for the four-step pipeline (filter → dedup → rank → queue), which makes debugging tractable for a solo operator. It runs as a single Docker container alongside RSSHub on the same Hetzner/DigitalOcean box. n8n has native HTTP, code, and database nodes, which cover everything this layer needs without paid integrations. **UNVERIFIED:** "fair-code" license details — n8n positions it as source-available; commercial resale is restricted but personal/internal use is free.
- **SQLite + numpy cosine similarity** is the right vector store at this scale. The dedup window is "last 7 days of posted items," which is at most a few hundred rows. A pgvector/Qdrant install pays cost and ops overhead for a problem that fits in 50 lines of Python. Switch when you cross ~10K vectors.
- **all-MiniLM-L6-v2** ([sentence-transformers docs](https://www.sbert.net/docs/pretrained_models.html)) runs on CPU, produces 384-dim embeddings, ships in a 90 MB model file, and gives "good enough" semantic similarity for "is this the same news as yesterday?" Cost: zero, beyond ~150 MB RAM on the VPS.
- **Claude Haiku 3.5** is the cheapest credible commercial ranker. UNVERIFIED current pricing on Anthropic's page — historical Haiku 3.5 list price was $0.80 / $4.00 per 1M input/output tokens ([anthropic.com/pricing](https://www.anthropic.com/pricing)). At 200 items/day, ~500 input tokens + 150 output tokens per item batched 20-at-a-time, monthly LLM bill lands around $1.50. The structured-output JSON mode (or simply prompting for JSON and validating) is reliable enough for this use case.
- **Notion** as the approval surface is the right call because the user is solo and already lives in browser/mobile contexts. Notion's free Personal plan gives unlimited blocks for 1 user. n8n's Notion node can create database rows; the user sees a queue view, picks "approve/reject" via a status select field, and an n8n trigger picks up "approved" rows on a 5-minute cron. Mobile-friendly via the Notion app.

The system stays under $2/month all-in for the filter/rank LLM, and is replayable from raw inputs because every stage writes to disk.

## Alternatives (and why not)

**Orchestration alternatives:**

- **Make.com — $9/mo Core plan, 10K ops/mo** ([make.com/en/pricing](https://www.make.com/en/pricing)). Verified pricing as of late 2025 promo ($9 vs. previous $10.59). Slick UI, but 10K ops disappears fast: at 200 items/day × ~5 ops per item × 30 days = 30K ops/mo, forcing the $19 Pro tier. Worse, ops are billed per *node execution*, so a 6-step rank flow burns 6 ops per item. Net: $19+/mo for what n8n does for $0.
- **Pipedream — free tier 100K invocations/mo** ([pipedream.com/pricing](https://pipedream.com/pricing)). Generous free tier; UNVERIFIED whether the free tier still includes credits-based limits on AI/LLM nodes in 2026. Code-first, not visual-first — fine if you prefer Python in cells but worse for "scan the flow at a glance" debugging.
- **Zapier — starts $19.99/mo Professional** ([zapier.com/pricing](https://zapier.com/pricing)). Premium-tax pricing for a personal project; Zaps are linear and lack the loop/aggregator nodes you need for batch ranking. Skip.
- **Pure Python script + cron** — free, full control, no GUI debug surface. The 90-minute time savings of n8n's visual flow are worth more than the $0 of cron when you're operating solo and not committing weekend hours.
- **Prefect / Dagster** — overkill. They are good answers to "I have 50 DAGs and an SRE team," not "I have one daily ranker."

**LLM-ranker alternatives** (full table below):

- **Claude Sonnet 4** — better reasoning, ~5× the cost. Worth it only if Haiku misranks frequently in production (track this in the eval log; switch if Sonnet consistently surfaces a top-3 item Haiku put outside top-5).
- **GPT-4o-mini** — comparable price to Haiku, very capable, but Anthropic's structured JSON adherence and prompt-cache support give Haiku a slight edge for this exact "score N items, return JSON" loop. Either is defensible.
- **Gemini 1.5 Flash / 2.0 Flash** — extremely cheap, big context window. Strong alternative if Google account is already wired up; the 1M-context window is wasted on this task, but the free-tier limits ([ai.google.dev/pricing](https://ai.google.dev/pricing)) can carry a small operator at $0/mo. UNVERIFIED current free-tier RPM for Flash 2.0 in 2026.
- **Local Llama 3.2 / 3.3 via Ollama** — $0 marginal cost, 100% privacy, zero rate limits. Real downsides: (a) the VPS is already running RSSHub + n8n + Postgres; adding a 7B model means upgrading from a $5 box to $20+. (b) Quality on "rank 20 AI news items by virality + originality fit" is genuinely worse than Haiku, especially for the originality-angle field. Use only if hosted on a separate workstation, or run on-demand via a Mac mini with Ollama and a Tailscale tunnel.

**Embedding alternatives:**

- **OpenAI `text-embedding-3-small`** — $0.02 / 1M tokens ([openai.com/api/pricing](https://openai.com/api/pricing)), 1536-dim, very strong quality. At 200 items/day × ~150 tokens × 30 days ≈ 900K tokens/mo = **$0.018/mo**. Genuinely free in practice. The argument for it over local: marginally better dedup at a rounding-error price. The argument against: adds a dependency and a vendor for a problem MiniLM solves for free.
- **Voyage `voyage-3-lite`** ([docs.voyageai.com](https://docs.voyageai.com/docs/pricing)) — UNVERIFIED current 2026 pricing; historically slightly higher quality than OpenAI-3-small on retrieval benchmarks. Niche win for an early-stage personal project.
- **Cohere `embed-english-light-v3.0`** — comparable quality, similar pricing tier. No reason to prefer over OpenAI unless already on Cohere.
- **`bge-small-en-v1.5`** (BAAI) — MTEB-leaderboard-competitive small model, runs on CPU, slightly higher quality than MiniLM at ~2× the size. Good drop-in if MiniLM produces too many false-positive "duplicates."

**Vector store alternatives:**

- **pgvector on Supabase free tier** ([supabase.com/pricing](https://supabase.com/pricing)) — free up to 500 MB and 50K MAUs. Real win is unifying app data + vectors in one Postgres. Use if you already need Supabase for newsletter capture or auth; otherwise, the extra hop isn't worth it for <10K vectors.
- **Chroma local** ([trychroma.com](https://www.trychroma.com/)) — Python-native, embedded mode runs in-process, persists to a folder. Fine choice; SQLite + numpy is just simpler.
- **Qdrant local** — production-grade, runs as a Docker sidecar. Overkill for this layer, becomes the right answer at >100K vectors or when you want hybrid (BM25+dense) retrieval.

**Approval surface alternatives:**

- **Airtable free** — 1000 records, similar UX to Notion, slightly better filtering. Fine. Notion wins on free-block ceiling and mobile UX for a solo user.
- **Telegram bot** — n8n has a Telegram node; bot sends "Approve / Reject / Postpone" inline buttons per item. Lowest-friction mobile approval; downside is the audit trail is in chat history rather than a structured store.
- **Plain markdown queue + git** — append candidates to `queue.md`, edit by hand, commit. Zero-cost, zero-vendor; high-friction for daily use. Reasonable backup-of-last-resort.

## Tool comparison table

**LLM rankers** (cost basis: 200 items/day, ~500 input + 150 output tokens each, batched 20×):

| Model | Input $/1M | Output $/1M | Est. $/mo at 200/day | Latency | JSON quality | Verdict |
|---|---|---|---|---|---|---|
| **Claude Haiku 3.5** | $0.80 | $4.00 | ~$1.50 | ~1.5s/batch | High (native tool-use/JSON) | **Primary pick** |
| Claude Sonnet 4 | ~$3.00 | ~$15.00 | ~$5.50 | ~3s/batch | Highest | Promote if Haiku misranks |
| GPT-4o-mini | ~$0.15 | ~$0.60 | ~$0.40 | ~2s/batch | High | Defensible alt |
| Gemini 1.5/2.0 Flash | ~$0.075 | ~$0.30 | ~$0.20 | ~1.5s/batch | High | Cheapest commercial |
| Llama 3.2 8B (Ollama, local CPU) | $0 | $0 | $0 (electricity) | ~30s/batch on $20 VPS | Medium-Low | Use only if local hardware exists |
| Llama 3.3 70B (Groq cloud) | ~$0.59 | ~$0.79 | ~$1.30 | sub-second | High | Strong alt; UNVERIFIED 2026 prices |

UNVERIFIED: All commercial prices above are as observed in 2024–2025 disclosures; check vendor pricing pages at decision time. Anthropic, OpenAI, and Google have all repriced models multiple times.

**Embeddings:**

| Model | Cost | Dim | Quality | Setup effort | Verdict |
|---|---|---|---|---|---|
| **all-MiniLM-L6-v2 (local)** | $0 | 384 | "Good enough" | 2 (pip install + 1st run download) | **Primary pick** |
| bge-small-en-v1.5 (local) | $0 | 384 | Slightly better than MiniLM | 2 | Drop-in upgrade |
| OpenAI text-embedding-3-small | $0.02/1M | 1536 | Excellent | 1 (just an API key) | Use if already on OpenAI |
| Voyage voyage-3-lite | UNVERIFIED ~$0.02/1M | 512 | Top-tier on retrieval | 2 | Marginal upgrade, extra vendor |
| Cohere embed-english-light-v3 | UNVERIFIED ~$0.10/1M | 384 | Good | 2 | No clear edge |

**Vector store / dedup index:**

| Tool | Cost | Best at | Effort | Verdict |
|---|---|---|---|---|
| **SQLite + numpy** | $0 | <10K vectors, embedded | 1 | **Primary pick** |
| Chroma (embedded) | $0 | 10K–1M, Python-native | 2 | Easy upgrade |
| Qdrant (Docker sidecar) | $0 + RAM | 100K+, hybrid search | 3 | Overkill now |
| pgvector on Supabase free | $0 | Unified app DB | 3 | Use if you already need Supabase |

**Orchestrator:**

| Tool | Cost | Auto feasibility (1-5) | Setup effort (1-5) | Verdict |
|---|---|---|---|---|
| **n8n self-hosted** | $0 + VPS | 5 | 3 | **Primary pick** |
| Pipedream free | $0 (100K invocations/mo) | 5 | 2 | Strong alt, code-first |
| Make.com Core | $9–19/mo | 5 | 1 | Pretty UI, ops cap bites |
| Zapier Professional | $19.99+/mo | 4 | 1 | Overpriced |
| Python + cron | $0 | 4 | 4 | Most control, least debuggability |

(Automation feasibility = how cleanly you can express the loop end-to-end without manual gluing. Setup effort = hours-of-yak-shaving on first install.)

## Detailed implementation

The pipeline runs as a single n8n workflow, triggered every 30 minutes by Schedule. Inputs come from the Ingestion layer's normalized table (Postgres or SQLite — same VPS). The flow is four sequential stages plus an asynchronous approval gate.

**Stage 1 — Hard filters.** This is a single SQL query that kills 70–80% of items before any LLM or embedding work happens. Anything else here would be wasting tokens. Filters applied in order:

- `posted_at >= now() - interval '24 hours'`
- `source_type IN allowlist` and `source_handle IN per-source allowlist` — explicitly seeded from anchor §1.2 verified handles. Reject @-replies entirely.
- `text` contains at least one keyword from the AI/ML lexicon (a curated 200-term list maintained in `keywords.yml`: "model", "transformer", "benchmark", "MMLU", "agent", "fine-tune", "open-source", "release", lab names, etc.).
- Reject if `text` matches the crypto/finance exclusion list ("token launch", "$AIXBT", "buy the dip", etc.).
- Engagement floor by source type (only enforced for X/Reddit, since arXiv has none): X likes ≥ 200 OR reposts ≥ 50; Reddit upvotes ≥ 100 OR comments ≥ 30; HN score ≥ 80. **Configurable** — these floors will need tuning in the first two weeks.
- Visual-potential heuristic: prefer items with `media[]` non-empty, OR text containing benchmark indicators ("MMLU", "GSM8K", "%", a number-with-units), OR text length 80–500 chars (tweet-shaped). Soft signal — passed to the LLM as a feature rather than enforced as a gate, because it has more false negatives than the others.

A single `WHERE` clause does this in <50 ms against the SQLite store.

**Stage 2 — Embedding-based deduplication.** For items that survive Stage 1, embed via local MiniLM and compare against the embeddings of items posted-or-rejected in the last 7 days. Cosine similarity > 0.85 → drop as duplicate; 0.75–0.85 → flag for the LLM as "near-duplicate, evaluate angle"; < 0.75 → pass through clean. The 0.85 threshold is the empirical sweet spot for MiniLM on news-headline-style text — it catches "OpenAI announces GPT-5.5" said by ten accounts, while still letting "GPT-5.5 hits 92% MMLU" through if the framing is genuinely new. Tune within the first month.

The embedding store is one SQLite table:

```sql
CREATE TABLE embedding_index (
  id TEXT PRIMARY KEY,
  posted_at TEXT NOT NULL,
  vec BLOB NOT NULL,         -- 384 float32s = 1.5 KB
  decision TEXT,             -- 'kept' | 'rejected' | 'posted'
  source_handle TEXT
);
CREATE INDEX idx_posted_at ON embedding_index(posted_at);
```

A 7-day window at 200 items/day = 1400 rows = ~2 MB on disk. Cosine similarity in numpy across 1400 vectors takes <5 ms on a $5 VPS — no ANN index needed.

**Stage 3 — LLM ranking (batched).** Survivors of Stage 2 (typically 30–60 items/day) go to Claude Haiku in batches of 20. The batch prompt asks for a single JSON array, one object per item, with: `score (1-10)`, `reason` (one sentence), `suggested_format` (one of `single_screenshot`, `carousel_3`, `talking_head`, `chart_callout`), `originality_angle` (one sentence — the wedge for the user's voiceover), and `recommended_commentary_seed` (10–25 words of suggested narration). Batching 20× cuts per-item input token cost by ~60% because the system prompt amortizes.

Top 5 by score per day are written to the Notion approval table; everything else is archived to a "rejected" SQLite table for retraining later. The user reviews the top 5 in the morning, marks 1–3 as "approved," and the downstream Authoring layer picks them up.

**Stage 4 — Approval gate.** A second n8n workflow runs every 5 minutes: query Notion for rows with `status = approved`, write them to the `render_queue` table, mark Notion row as `status = queued`. This decouples approval from rendering — if the Authoring layer is down, approvals just queue up.

**Failure handling at each stage.** Stages 1–2 are deterministic; failures are exceptions, not silent skips. Stage 3 LLM calls retry once with exponential backoff; if they still fail, the items default to "needs human review" rather than "auto-approve" or "auto-reject" — this is the safe failure mode for a content pipeline. Stage 4 has no business logic to fail.

### Concrete code/config snippets

**`keywords.yml` (excerpt):**

```yaml
ai_ml_required_any:
  - model
  - transformer
  - benchmark
  - "fine-tune"
  - agent
  - rag
  - mmlu
  - gsm8k
  - humaneval
  - inference
  - "open-source"
  - "open source"
  - opensource
  - release
  - "weights"
  - openai
  - anthropic
  - deepmind
  - meta ai
  - mistral
  - "hugging face"

excluded_any:
  - "$AIXBT"
  - "buy the dip"
  - "token launch"
  - "moon"
  - rugpull
  - "presale"

source_authority_tier:
  OpenAI: 1
  AnthropicAI: 1
  GoogleDeepMind: 1
  MetaAI: 1
  MistralAI: 1
  xai: 1
  huggingface: 1
  sama: 1
  karpathy: 1
  ylecun: 1
  demishassabis: 1
  gdb: 1
  ilyasut: 1
  _akhaliq: 2
  rowancheung: 2
  minchoi: 2
  nickadetc: 2
  "r/LocalLLaMA": 3
  "r/MachineLearning": 3
  "cs.AI": 4
```

**Stage 1 SQL filter:**

```sql
SELECT id, source_type, source_handle, text, media, engagement, posted_at
FROM ingested_items
WHERE
  posted_at >= datetime('now', '-24 hours')
  AND source_handle IN (SELECT handle FROM source_allowlist)
  AND (
    (source_type = 'x' AND (json_extract(engagement, '$.likes') >= 200
        OR json_extract(engagement, '$.reposts') >= 50))
    OR (source_type = 'reddit' AND (json_extract(engagement, '$.score') >= 100
        OR json_extract(engagement, '$.replies') >= 30))
    OR source_type IN ('arxiv', 'hf_papers', 'newsletter')
  )
  AND id NOT IN (SELECT id FROM filter_decisions WHERE decided_at >= datetime('now', '-7 days'))
ORDER BY posted_at DESC;
```

**Stage 2 dedup (Python, runs in n8n Code node):**

```python
import sqlite3, numpy as np
from sentence_transformers import SentenceTransformer

model = SentenceTransformer("all-MiniLM-L6-v2")  # cached on first run

def is_duplicate(item_id: str, text: str, conn: sqlite3.Connection,
                 threshold_drop: float = 0.85,
                 threshold_flag: float = 0.75) -> tuple[str, float]:
    new_vec = model.encode(text, normalize_embeddings=True)
    rows = conn.execute(
        "SELECT id, vec FROM embedding_index "
        "WHERE posted_at >= datetime('now', '-7 days')"
    ).fetchall()
    if not rows:
        return ("clean", 0.0)
    mat = np.stack([np.frombuffer(r[1], dtype=np.float32) for r in rows])
    sims = mat @ new_vec  # already normalized -> cosine
    top = float(sims.max())
    if top >= threshold_drop:
        return ("duplicate", top)
    if top >= threshold_flag:
        return ("near_duplicate", top)
    return ("clean", top)

def persist_embedding(item_id: str, text: str, decision: str,
                      conn: sqlite3.Connection):
    vec = model.encode(text, normalize_embeddings=True).astype(np.float32)
    conn.execute(
        "INSERT OR REPLACE INTO embedding_index (id, posted_at, vec, decision) "
        "VALUES (?, datetime('now'), ?, ?)",
        (item_id, vec.tobytes(), decision)
    )
    conn.commit()
```

**Stage 3 ranking prompt (system + batch user message):**

```
SYSTEM:
You are the editorial filter for an AI-news short-form video channel.
The channel posts 1-3 videos/day to Instagram Reels and YouTube Shorts.
Each video must satisfy YouTube's Inauthentic Content policy by adding
"meaningful original commentary" beyond the source post.

For each candidate item, produce JSON with these fields:
{
  "id": "<echo>",
  "score": 1-10,             // virality x originality-fit x visual-potential
  "reason": "<one sentence>",
  "suggested_format": "single_screenshot|carousel_3|talking_head|chart_callout",
  "originality_angle": "<one-sentence wedge for the creator's commentary>",
  "recommended_commentary_seed": "<10-25 words of seed narration>"
}

Score rubric:
9-10: major-lab release, novel benchmark, clear visual, strong original-take potential
7-8:  meaningful research drop OR strong creator post with screenshot-able core
5-6:  interesting but commodity (covered by 5+ other channels today)
1-4:  weak signal, recycled, or no visual hook

Return ONLY a JSON array, no prose, no code fences.

USER:
Today is 2026-06-06. Last 24h items:
[
  {"id": "abc...", "source": "@OpenAI", "tier": 1, "text": "...", "engagement": {"likes": 12400}},
  ...20 items...
]
```

**n8n flow JSON sketch (truncated; nodes labeled, connections implied by order):**

```json
{
  "name": "filter-rank-v1",
  "nodes": [
    { "name": "Cron-30min",     "type": "n8n-nodes-base.scheduleTrigger",
      "parameters": { "rule": { "cron": "*/30 * * * *" } } },
    { "name": "Stage1-HardFilter", "type": "n8n-nodes-base.executeQuery",
      "parameters": { "query": "<SQL from Stage 1>" } },
    { "name": "Stage2-Dedup",    "type": "n8n-nodes-base.code",
      "parameters": { "language": "python", "code": "<dedup snippet>" } },
    { "name": "Stage2-PartitionClean", "type": "n8n-nodes-base.if",
      "parameters": { "conditions": "{{$json.dedup_decision}} != 'duplicate'" } },
    { "name": "Stage3-BatchOf20", "type": "n8n-nodes-base.itemLists",
      "parameters": { "operation": "splitOutItems", "batchSize": 20 } },
    { "name": "Stage3-ClaudeHaiku", "type": "n8n-nodes-base.httpRequest",
      "parameters": {
        "url": "https://api.anthropic.com/v1/messages",
        "method": "POST",
        "headers": { "x-api-key": "={{ $env.ANTHROPIC_API_KEY }}",
                     "anthropic-version": "2023-06-01" },
        "body": { "model": "claude-haiku-3-5",
                  "max_tokens": 4000,
                  "messages": [
                    { "role": "user",
                      "content": "<batch prompt template from above>" }
                  ] }
      } },
    { "name": "Stage3-ParseJSON",     "type": "n8n-nodes-base.code" },
    { "name": "Stage3-PickTop5Today", "type": "n8n-nodes-base.code" },
    { "name": "Stage3-WriteToNotion", "type": "n8n-nodes-base.notion",
      "parameters": { "resource": "databasePage", "operation": "create",
                      "databaseId": "={{ $env.NOTION_QUEUE_DB }}" } },
    { "name": "Stage3-PersistDecisions", "type": "n8n-nodes-base.executeQuery" }
  ]
}
```

A second, simpler workflow polls Notion every 5 minutes for `status=approved` rows and writes them to the `render_queue` table picked up by the Authoring layer.

## Cost ladder (Tier 0 / Tier 1 / Tier 2)

**Tier 0 — All-free / hobby (target: $0/mo on top of VPS).** Local Ollama + Llama 3.2 8B for ranking, MiniLM for embeddings, SQLite for everything, n8n self-hosted, plain `queue.md` file in git for approvals, manual `python rank.py` cron call. The realistic price tag is the VPS upgrade if the model spills RAM (8B Q4 needs ~6 GB) — a $20 Hetzner box vs. a $5 box. Net delta: **+$15/mo for hardware to save $1.50/mo on Haiku**, which is a bad trade unless privacy is paramount. Only valid Tier 0 path is to run Ollama on a Mac mini at home and tunnel via Tailscale — true $0 marginal cost, but adds an "is the home box up?" dependency.

**Tier 1 — Recommended primary (~$1.50–2/mo).** Claude Haiku 3.5 ranker + local MiniLM + SQLite + n8n + Notion free. The actual measured cost of LLM calls for the filter/rank loop only. This is the recommendation.

**Tier 2 — Premium quality (~$6–10/mo).** Claude Sonnet 4 ranker (~$5.50/mo at 200 items/day) + OpenAI text-embedding-3-small for embeddings (~$0.02/mo) + Supabase pgvector (free tier, but adds operational surface) + n8n + Notion. Promote only if the Tier 1 eval log (kept as an automatic side-effect of the workflow) shows Haiku consistently mis-ranks the top item or hallucinates `originality_angle`.

The cost ladder for *the layer* is shallow — the LLM bill at Tier 1 is rounding error on a $5 VPS already amortized across the whole pipeline. Move money to other layers (voiceover quality, music licensing, render farm) before paying for a smarter ranker.

## Decision matrix

| Decision | Pick if... | Don't pick if... |
|---|---|---|
| **n8n** | You want a visual flow you can debug at 11 PM | You only know Python and prefer code-first |
| **Pipedream** | You're code-first and want generous free invocations | You want a UI to scan flows visually |
| **Make.com** | Visual-first AND you already use it for other automations | You'll cross 10K ops/mo (likely) |
| **Claude Haiku** | You want the cheapest credible JSON ranker | You're already deeply on the OpenAI ecosystem |
| **GPT-4o-mini** | You're already on OpenAI and want one vendor | You want best-in-class JSON adherence |
| **Gemini Flash** | You want the absolute cheapest commercial path or have free credits | You don't want a third vendor in the mix |
| **Local Llama (Ollama)** | You have a home box you can tunnel to | Your only host is the $5 VPS |
| **MiniLM (local)** | Embedding cost is sensitive AND quality is "good enough" | You need top-tier retrieval quality |
| **OpenAI 3-small** | You're already on OpenAI; pennies/mo | You want zero vendor footprint |
| **SQLite + numpy** | <10K vectors, embedded, simple | You're going to grow past 100K within 6 months |
| **pgvector on Supabase** | You already need Supabase for newsletter capture | You don't have other Supabase needs |
| **Notion approval** | You live in Notion already, want mobile UX | You want zero new vendors — use Telegram bot |
| **Telegram bot approval** | Lowest mobile friction, audit-trail can live in chat | You want a structured audit trail |

## Failure modes and mitigations

**LLM hallucination on ranking.** Haiku will occasionally invent benchmark numbers in the `reason` field, or write a confident `originality_angle` for a tweet that doesn't support it. Mitigations: (a) the prompt instructs "ground reasons in the provided text only"; (b) the user reviews 5 items/day, so a hallucinated reason is caught before publish; (c) keep a one-line eval log per approved item ("did the reason match the source?") to spot drift; (d) the `recommended_commentary_seed` is explicitly a *seed*, not a script — the user owns the final voiceover. Hard backstop: never let LLM output flow past the human approval gate without review.

**Embedding drift over time.** MiniLM was trained in 2021; "DeepSeek" or "Mamba-2" weren't in its vocabulary. New entity names cluster oddly, occasionally tagging a genuinely-new release as a near-duplicate of last week's coverage. Mitigations: (a) lower drop threshold from 0.85 to 0.88 if false-positive duplicates show up; (b) the "near-duplicate, 0.75–0.85" band routes to LLM rather than auto-rejecting, so the LLM can override; (c) every quarter, swap in `bge-small-en-v1.5` or rebuild embeddings with `text-embedding-3-small` and re-test the threshold. Schedule the retest as a calendar reminder, not a vague intent.

**Dedup over-filtering legitimate updates.** "OpenAI announces GPT-5.5 is GA" three days after "OpenAI announces GPT-5.5 in research preview" looks similar to MiniLM but is meaningfully new. Mitigations: (a) include an `entity_diff` heuristic — if the new item contains a token not present in any near-duplicate match (e.g., "GA", "open-weights", "API", "free tier"), bump it back into the LLM stage; (b) the LLM's `originality_angle` field explicitly asks "what's new versus prior coverage," so the LLM can rescue near-duplicates; (c) keep the rejection log queryable so the user can sanity-check "did we miss anything important this week?" once a week.

**Source authority drift.** A handle on the allowlist starts retweeting low-signal noise. Mitigations: (a) per-handle quality score updated weekly from approval/rejection ratio; (b) auto-demote tier 1 → tier 2 if rejection rate exceeds 80% over 30 days; (c) keep `source_handle_audit.md` in the repo with manual notes ("@gdb mostly Codex marketing now," "@karpathy back to teaching content").

**LLM provider outage / pricing change.** Anthropic ships a model deprecation or 5× price hike. Mitigations: (a) the rank step is one HTTP node — swap model in <1 minute; (b) the prompt is provider-portable (no Anthropic-specific tool blocks); (c) keep a quarterly "alt model" smoke test that runs the last 7 days of items through GPT-4o-mini and Gemini Flash, comparing top-5 overlap with Haiku. If overlap is high, switching is cheap.

**Approval-gate bypass risk (the soft one).** A solo operator gets sloppy and starts rubber-stamping the whole top-5 every morning. Mitigations: (a) the Notion view enforces a "type the originality angle in your own words" required field before status flips to approved — small friction, big behavior change; (b) downstream Authoring layer rejects items where the user-typed originality angle is identical to the LLM's `originality_angle` field (paste detector); (c) weekly self-audit: review last 7 days of posts against Inauthentic Content rule sub-tests.

**Notion as single point of failure.** Notion outage = no approvals. Mitigations: (a) n8n flow falls back to writing the same row to `queue.md` in the git repo if Notion API errors; (b) Notion is the UX, not the source of truth — the SQLite `render_queue` table is canonical.

**Cost runaway.** Bug in the loop calls Haiku in a tight retry. Mitigations: (a) hard daily cap in n8n environment (`MAX_LLM_CALLS_PER_DAY=500`) checked via a shared counter; (b) Anthropic dashboard daily usage alert at $0.50/day; (c) each batch logs token counts to a CSV.

## Open questions

1. **Engagement floors need empirical tuning.** The 200-likes/50-reposts X floor is a guess. The right answer is "track the engagement of items the user actually approves over the first 30 days, set the floor at the 25th percentile of that distribution."
2. **Is `source_authority_tier` in the schema worth its complexity vs. a flat allowlist?** Tiers theoretically let the LLM weight authority, but adds a maintenance surface (who's tier 1?). Could be flattened to "allowlisted yes/no" for v1 and added back if the LLM rankings need it.
3. **Should `near_duplicate` items go to the LLM as one batch with a flag, or as a separate ranking pass with a different prompt?** Cleaner mental model is "one batch, one prompt, one flag field" — but the prompt gets longer. Test both in week 1.
4. **How is the user's own commentary fed back into the loop?** If the user consistently chooses certain `suggested_format`s or rewrites the `originality_angle` in a recognizable way, that signal should refine the prompt. Open: implement a monthly prompt-refresh ritual where the user's approved-and-edited rows seed a few-shot block in the next month's prompt. **UNVERIFIED:** whether 5–10 shots beats Haiku's zero-shot at this task — likely yes for `originality_angle`, marginal for `score`.
5. **Notion vs. Airtable vs. Telegram for approvals — which is fastest in practice?** A 2-week parallel test is cheap. Track median time-from-LLM-write to user-approval per surface.
6. **Carousel-first vs. Reel-first decision lives in the Authoring layer**, but `suggested_format` here drives it. The format taxonomy (`single_screenshot`/`carousel_3`/`talking_head`/`chart_callout`) is an early guess and will need expansion. Open: add `chart_callout_with_voiceover` and `tweet_thread_recap` once the first month of posts shows actual format mix.
7. **Audit-trail retention.** SQLite store grows ~2 KB/item × 200/day × 365 = ~150 MB/year — fine. But the embedding store can be pruned to 30 days; the decision log probably wants to keep 1 year for "did we already cover X" lookups beyond the 7-day dedup window. Decide retention policy explicitly.
8. **YT Inauthentic Content compliance check inside the LLM prompt.** Currently the prompt mentions the policy but doesn't enforce per-item. Worth adding a `inauthentic_content_risk: low|medium|high` field with a one-line "what would have to be true to clear YPP review for this item." Cheap to add, raises ceiling on the user's downstream commentary effort. UNVERIFIED whether Haiku's calibration on this judgment is reliable enough — needs eval.
9. **Should rejected-but-near-miss items be re-surfaced 24h later** if they're still trending? Cheap to add (one more SQL clause), useful for "slow burn" research papers that take a day to peak. Worth a v2 experiment.
10. **Cross-layer: how does this layer signal to the Authoring layer when ALL of today's top-5 are rejected?** The user takes a day off; Authoring shouldn't ship anything. Open: add a daily heartbeat row "approved_today_count" so Authoring can no-op cleanly.

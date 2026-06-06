# Claude Code as the LLM Layer (Cost Killer)

> Decision doc: use the user's existing Claude Code subscription to power the Filter/Rank and Drafting layers instead of paid API calls. Pattern, trade-offs, integration points, fallback plan.
>
> Last updated: 2026-06-06 | Status: **Recommended for solo / personal-project tier**

---

## TL;DR

- The user has a paid Claude Code subscription that runs in terminal. Claude Code provides Sonnet (and at higher tiers, Opus) interactively AND non-interactively via `claude -p "<prompt>"`.
- Original architecture budgeted **~$5–15/mo of Anthropic API spend** for Filter/Rank + Drafting (Haiku as ranker + Sonnet as drafter).
- **Replacing both with Claude Code subscription LLM = $0 marginal**, model quality goes UP (Sonnet >> Haiku for ranking), and the natural rate-limit cadence aligns with the manual-posting workflow.
- Trade-off: pipeline becomes **operator-triggered** rather than fully autonomous on a cron. Acceptable because posting is already manual.
- Net savings vs the prior recommended stack: **~$10/mo perpetually**, ~$120/yr.
- Keep Anthropic API key as **paid fallback** for unattended overnight runs (rare).

---

## Why this works

The architecture as previously specified was already human-in-the-loop:
- Ingestion runs on cron (autonomous, free).
- Filter/Rank runs on cron, but feeds into a **Notion approval view** the user reviews.
- Drafting runs after approval.
- Asset assembly runs after drafting.
- **Posting is fully manual** by user choice.

So the natural rhythm is: **user opens their machine, processes the day's queue, posts**. Claude Code fits this perfectly — it's a tool the user is already using daily, runs locally, has session context, and the rate limits enforce a sane "do this once or twice a day" cadence which matches the actual workflow.

The ONLY thing Claude-Code-as-LLM gives up vs pure API is: unattended overnight automation. But for 3 posts/day on a personal project, "unattended overnight" was never the right design.

---

## The two patterns

### Pattern A: Claude Code as a CLI subprocess

Use `claude -p "<prompt>"` from within scripts. Claude Code reads/writes files, returns to stdout, exits.

```bash
# Rank today's ingested items
claude -p "$(cat prompts/rank.md) $(cat data/raw/today.json)" > data/ranked/today.json

# Draft the top 3
for item in $(jq -r '.[0:3] | .[] | .id' data/ranked/today.json); do
  claude -p "Draft a short-form post for item $item using the voice doc and few-shot examples in this repo." > "data/drafts/$item.json"
done
```

**Use when:** the user is at their machine and wants to "process the queue" with a single command.

**Pros:**
- Uses the subscription budget, $0 marginal.
- Sonnet quality on every call (vs Haiku in the API plan).
- Reads/writes local files natively.
- Can use the project's `CLAUDE.md` file for shared context.

**Cons:**
- Still single-threaded and rate-limited; not for fan-out parallelism.
- Subprocess invocation has 5-15s startup overhead per call.
- Output parsing is best-effort — instruct Claude to wrap structured JSON in fences.

### Pattern B: Claude Code as the operator's daily ritual

Don't subprocess at all. Just open `claude` in the project directory and run **slash commands** the user has saved:

- `/ingest-today` — runs the ingestion shell script
- `/rank-today` — Claude reads the raw items, writes ranked output
- `/draft-top-3` — Claude reads ranked top 3, writes drafted JSON
- `/assemble-queue` — runs the Remotion render script

This is the **recommended pattern**. The user opens claude with their morning coffee, runs `/rank-today` → reviews top 5 in Notion → runs `/draft-top-3` → reviews drafts → runs `/assemble-queue` → posts manually. Total time: 10-15 min/day.

**Use when:** the user wants the workflow to feel like talking to an assistant rather than running a Python pipeline.

**Pros:**
- Maximum quality (Sonnet/Opus on every step).
- Conversational error recovery — if a draft is off, the user just says "redo with sharper opening".
- $0 marginal LLM cost.
- The `CLAUDE.md` file in the project root becomes the canonical voice doc and few-shot library, automatically loaded on every session.
- Subagents can be dispatched for parallel ranking of batches if rate limits allow.

**Cons:**
- Requires user presence (acceptable — already true for manual posting).
- Slash commands need to be authored once (one-time effort).
- If the user is offline / on vacation, queue stops moving (mitigation: API fallback for these days, see below).

---

## Recommended setup

### 1. Add a `CLAUDE.md` to the project root

```markdown
# AI News Shorts — Pipeline Context

You are operating inside the ai-news-shorts pipeline. Primary references:
- Voice: see voice.md
- Few-shot examples: see drafts/_examples/
- Output JSON schemas: see schemas/

When asked to rank or draft, ALWAYS follow the system prompts in prompts/.
NEVER invent benchmarks or quotes that aren't in the source text.
ALWAYS produce output JSON wrapped in fenced code blocks.
```

This auto-loads on every Claude Code session in this directory.

### 2. Save slash commands in `~/.claude/commands/`

Files like `~/.claude/commands/rank-today.md`:

```markdown
Read all items in `data/raw/$(date +%Y-%m-%d).json`.

For each item, score it 1-10 based on:
- Source authority (official > top researcher > newsletter > Reddit)
- Freshness (last 24h)
- Visual potential (chart/screenshot worthy)
- Originality (vs items already in `data/posted/`)

Write the result to `data/ranked/$(date +%Y-%m-%d).json` with fields:
{ id, score, reason, suggested_format, originality_angle, recommended_commentary_seed }

Return only the top 5 in your final response.
```

User invokes with `/rank-today` in the Claude session.

### 3. Subagent dispatch for batches (optional)

For 200+ ingested items/day, dispatch a subagent per batch of 20:

```javascript
// Inside a workflow script or `/rank-batch` slash command
parallel(batches.map(batch => () =>
  agent('Rank these 20 items per the rank.md prompt: ' + JSON.stringify(batch))
))
```

This sidesteps single-call rate limits while staying inside the subscription budget.

### 4. Fallback to paid API for unattended days

When the user is on vacation / offline, fall back to a tiny cron that runs Haiku via the Anthropic API. Cost is $1.50–2/mo at most.

```yaml
# .env
LLM_MODE=claude_code  # or 'api'
ANTHROPIC_API_KEY=sk-...   # only used when LLM_MODE=api
```

The pipeline picks based on `$LLM_MODE`. Operator can flip it manually before going offline. Cost: **$0 normally, $1.50–2/mo only on weeks the operator is away**.

---

## Cost comparison

| Component | Original API plan | Claude-Code plan | Delta |
|-----------|-------------------|------------------|-------|
| Filter/Rank LLM | Haiku ~$1.50/mo | Sonnet via Claude Code subscription | **-$1.50/mo** |
| Drafting LLM | Sonnet ~$5–10/mo | Sonnet via Claude Code subscription | **-$5–10/mo** |
| Drafting Judge | Haiku ~$0.50/mo | Same Claude Code session can self-critique | **-$0.50/mo** |
| Embeddings | local MiniLM ($0) | local MiniLM ($0) | $0 |
| Fallback API | n/a | Haiku for offline days, ~$0–2/mo | +$0–2/mo |
| **Total LLM line item** | **$7–12/mo** | **$0–2/mo** | **-$7–10/mo** |

Annualized: **~$84–120/yr saved.**

---

## What this changes in the architecture

### Sequence diagram (operator daily ritual)

```
[06:00] Cron on VPS: Ingestion → SQLite (raw items)              [autonomous, $0]

[09:00] Operator opens claude in project repo
        │
        ├─► /rank-today
        │   Claude reads data/raw/2026-06-06.json
        │   Claude writes data/ranked/2026-06-06.json
        │   Operator reviews top 5 in Notion (auto-synced view)
        │
        ├─► /draft-top-3
        │   Claude reads ranked top 3 + voice.md + few-shot
        │   Claude writes data/drafts/<id>.json (3 files)
        │   Operator skims drafts, edits any commentary
        │
        ├─► /assemble-queue
        │   Bash runs Remotion render for each draft
        │   Output: data/queue/<id>.mp4 + caption.txt
        │
        └─► Operator pulls 3 MP4s to phone, posts to IG/YT manually
            Operator marks "posted" in Notion

[evening] Operator captures analytics for posted-3 days ago, feeds back
```

### Decision: which pattern when?

| Situation | Use |
|-----------|-----|
| Daily operation, operator at machine | **Pattern B (slash commands)** |
| Backfill / bulk reranking | **Pattern A (subprocess)** |
| Operator on vacation, unattended | **API fallback (env flag)** |
| Real-time / breaking news (out of scope per arch) | API only (n/a here) |

---

## Updates to the prior docs

The following sections in the prior architecture should be considered superseded for the personal-project tier:

### `layers/02-filter-rank.md`
- "Claude Haiku 3.5 ranker (~$1.50/mo)" → **Claude Code session running Sonnet, $0 marginal**
- The ranking prompt content is unchanged; only the invocation model changes.

### `layers/03-drafting.md`
- "Claude Sonnet 4.5 via Anthropic API ($5–10/mo)" → **Claude Code session running Sonnet, $0 marginal**
- Prompt caching benefit is now N/A (Claude Code handles context internally) but offset by Sonnet quality being applied to every step including ranking.
- Judge gate runs in the same session via a follow-up message rather than a second API call.

### `operations/cost-optimization.md`
- §5 "Where NOT to cheap out: Drafting model (Sonnet $5–10/mo)" → still true conceptually, but **the existing Claude Code subscription IS the Sonnet line item**. The $5–10/mo budget is reallocated.
- §8 Recommended starting budget: **Month 1 drops from $0–10 to ~$0** (just the $5 VPS, not LLM). Month 6 drops from $25–40 to ~$15–25.

### `operations/tool-decision-matrix.md`
- Master table: rows for "Claude Sonnet 4.5 (API)" and "Claude Haiku 3.5 (API)" should be re-tagged from primary (✓) to fallback (◯), with a new primary row "Claude Code (subscription)".

### `operations/execution-plan.md`
- Phase 1 (weeks 1–2): "Set up Anthropic API key + billing alert" → **drop or defer**. Replace with "Author 4 slash commands in `~/.claude/commands/`: `/rank-today`, `/draft-top-3`, `/assemble-queue`, `/post-checklist`."
- Phase 4: "Monitor LLM cost" → **monitor Claude Code rate-limit consumption** (track in CLAUDE.md if you hit limits).

---

## Risk register (Claude-Code-as-LLM specific)

| Risk | Likelihood | Severity | Mitigation |
|------|-----------|----------|------------|
| Claude Code rate-limit hit during morning ritual | Medium | Low | Run `/rank-today` first (cheap), then drafting (heavier). Spread across 5h window. Or upgrade Claude tier. |
| Operator forgets to run daily ritual → queue stale | Medium | Medium | iCal reminder at 9am. Notion view shows "items unranked > 24h" alert. |
| Operator goes on vacation → no posts | Low (planned) | Medium | Pre-render 5 days of evergreen posts before leaving. Or flip `$LLM_MODE=api` for a week (~$1.50). |
| Claude Code price/policy change | Low (long-term) | Medium | Keep Anthropic API integration tested monthly so failover is one env-var flip away. |
| Slash commands drift from updated voice doc | Medium | Low | Slash commands reference voice.md by path, not content; voice.md is the source of truth. |
| User wants to share pipeline with a collaborator | Out of scope | n/a | Personal project. If shared, switch to API mode for the collaborator who lacks Claude Code. |

---

## When to revert to paid API

Switch back to a fully-API pipeline if any of:

1. Posting volume scales to **>10/day** consistently — rate limits start to bite.
2. The pipeline is published as a service / used by another person.
3. Operator wants **truly unattended** daily posting (i.e., reverses the manual-posting decision).
4. Claude Code subscription rate limits are reduced materially.

Until any of those, **the Claude-Code-as-LLM pattern is strictly dominant** for this project: same or better quality, lower cost, fits the existing manual workflow.

---

## Action items

1. Create `CLAUDE.md` in project root with voice + few-shot pointers.
2. Create 4 slash commands: `/rank-today`, `/draft-top-3`, `/assemble-queue`, `/post-checklist`.
3. Add `LLM_MODE` env var to pipeline scripts (default `claude_code`, flag for `api`).
4. Test `claude -p` subprocess invocation works headlessly on the VPS for the cron-driven ingestion summary (1 query/day max).
5. Track rate-limit usage during the first 30 days; tune split between subprocess and slash-command patterns.

# Niche-Relevance Filtering for Live Discovery

> Spec date: 2026-06-18 · Status: approved, ready for implementation plan
> Branch context: `feat/autopilot-tui`

## Problem

The live TUI discovery path (`scripts/pipeline/sources.py:discover()`) scrapes
sources, dedups, and **sorts by engagement only** — `engagement_key` =
`(score, num_comments)` DESC (`sources.py:57-65`). There is no relevance, niche,
or quality filtering at all. Two concrete failures:

1. **Irrelevant junk appears** — off-niche posts (crypto, drama, non-AI memes)
   clutter the candidate list.
2. **Good stuff gets buried** — a highly relevant, substantive post ranks below
   a viral-but-shallow one because ranking is engagement-only (upvotes, with
   comments as the tiebreak).

The repo *already* contains a complete deterministic filtering subsystem
(`keywords.yml` + `scripts/prefilter.py`: keyword gate, crypto exclusion,
4-tier source authority, freshness, visual-signal, blended score) — but it is
wired to the **legacy batch** pipeline (`data/raw/*.jsonl`), NOT the live scrape.
This spec does not reuse prefilter.py directly; it introduces an LLM judge,
which the user explicitly chose over the keyword approach for quality.

**Explicitly out of scope:** independent media download. The user is fine
downloading media manually. This spec touches discovery/ranking only.

## Decisions (from brainstorming)

| # | Decision |
|---|----------|
| 1 | Pain to fix: **drop junk** + **stop burying good stuff** (authority/freshness secondary) |
| 2 | Behavior: **hard-drop** off-niche junk, then **re-rank** survivors |
| 3 | Relevance engine: **LLM judge from the start** (quality over speed/cost) |
| 4 | Niche definition: **editable profile file** (`channel.yaml`) — configurable + shareable; completes the partially-done BACKLOG niche-ranking item (currently only the Setup-screen AI recommendation) |
| 5 | Final ordering: **relevance × engagement blend**, relevance primary |
| 6 | Integration shape: **Approach A** — batch-judge inside `discover()`, one LLM call per run, TUI unchanged |

## Architecture

```
scrape sources → _merge_dedup_sort → judge_relevance (NEW) → _apply_relevance (drop !keep + annotate + blend-sort) → return
```

Three units, each independently testable:

### 1. `channel.yaml` (repo root) — niche profile

Editable, prose-driven niche definition. Editing the niche = editing this file,
never code. Also serves as the per-channel config that makes the pipeline
shareable as a product.

```yaml
# channel.yaml — defines what this channel covers, for relevance judging.
name: BinaryFeed
audience: "Builders, ML engineers, and AI-curious developers"
relevance_filter: true          # master kill switch; false = pure upvote sort (today's behavior)
niche: |
  AI and machine learning news for people who build. Model releases,
  research breakthroughs, dev tools, agentic systems, open-weights drops,
  benchmarks, and the occasional sharp industry take.
in_scope:
  - New model / product releases (any lab)
  - Research papers with a concrete result
  - Dev tools, agent frameworks, open-source AI
  - Benchmarks, capability demos, "built with X" showcases
out_of_scope:
  - Crypto / web3 / token noise
  - Generic startup or VC drama with no AI substance
  - Pure memes with no informational hook
  - Politics, unless it's directly AI policy
tone_fit: "Substance over hype. A post should give us something real to say."
```

### 2. `scripts/pipeline/relevance.py` — the LLM judge

Modeled on `scripts/pipeline/ranking.py` (tier-dispatch + `_normalize`) and
`scripts/auto_draft.py` (the `claude -p` template — note that file is at
`scripts/auto_draft.py`, NOT under `scripts/pipeline/`). **Two invocation paths,
then a catch-all fallback:**
1. `ANTHROPIC_API_KEY` set → one Anthropic call, forced tool schema.
2. Else → `claude -p` CLI subprocess, parse JSON from stdout.
3. ANY failure of both → **fail open** (see Error Handling).

**Model id:** `relevance.py` imports `RANK_MODEL` from `ranking.py` (one source
of truth; currently `"claude-sonnet-4-5"`). It does NOT redeclare the literal.

#### Synthetic round-trip key (must-fix — do NOT key on candidate `id`)

The candidate pool's own `id` is **not safe** to round-trip through the LLM:
RSS rows set `id = row.get("id") or ""` (`sources.py:82`), and dedup collapses
url-first (`dedup_key`, `sources.py:52-54`), so many survivors carry `id=""` —
matching verdicts back on `id` would silently drop or collide them.

Instead, `judge_relevance` assigns a **synthetic per-call key** `"c0","c1",…`
by enumerating the pool, injects that key in the prompt, requires the model to
echo it, and matches verdicts back on it — fully independent of candidate `id`.

**One batched call per discovery run.** Forced tool output:

```python
RELEVANCE_TOOL = {
  "name": "judge_relevance",
  "input_schema": {"type": "object", "required": ["verdicts"], "properties": {
    "verdicts": {"type": "array", "items": {
      "type": "object",
      "required": ["key", "relevance", "keep", "reason"],
      "properties": {
        "key":       {"type": "string"},                       # synthetic key (c0,c1,…), echoed back
        "relevance": {"type": "number", "minimum": 0, "maximum": 10},
        "keep":      {"type": "boolean"},                      # false = hard-drop
        "reason":    {"type": "string"},                       # prompt asks for <=12 words; NOT validated
      }}}}}}
```

(The JSON-schema `minimum`/`maximum` are advisory only — `tool_use.input` is not
validated against the schema, and the CLI path has no schema at all. All bounds
are enforced in code on ingest, below.)

#### Compact projection (must-fix — never `json.dumps` the candidate)

The prompt is built from **only** `{key, title, source_handle, body[:BODY_TRUNCATE]}`
per candidate, where `BODY_TRUNCATE = 300` (a named constant, characters not
tokens, so a test can assert it). The full candidate dict is never serialized —
it still carries the bulky `raw` passthrough (`sources.py:96/176/208`). Title is
sent untruncated. Note: reddit-scrape candidates have `body=""` (selftext isn't
populated from the shreddit listing), so judging there is title-driven; the
prompt must not assume body is informative.

#### Verdict normalization on ingest (must-fix — clamp + default, never trust raw)

Every verdict field is normalized as it is read; a raw/None/out-of-range value
must never reach the blend:

```python
try:
    relevance = max(0.0, min(10.0, float(raw.get("relevance", 5.0))))
except (TypeError, ValueError):
    relevance = 5.0                       # non-numeric ("high", "", null) → neutral
keep = bool(raw.get("keep", True))        # missing keep → keep (fail-open intent)
```

A per-field exception degrades that one field to neutral — it must NOT raise,
since an uncaught raise would discard ALL verdicts via the outer fail-open.

#### Output-size guard (must-fix — don't silently truncate the verdict array)

A live multi-subreddit scrape can yield 100–300 candidates; a fixed
`max_tokens=1024` (as in `ranking.py`) would truncate the verdict array
mid-JSON. So size the output budget to the pool:
`max_tokens = min(8192, 64 + 48 * len(candidates))`, and on the API path detect
`resp.stop_reason == "max_tokens"` → treat as failure → full fail-open. (Chunking
into ~40-item batches is a documented scale path, NOT built here.)

#### Coverage guard + hallucinated-key guard (must-fix)

After matching verdicts to synthetic keys:
- **Hallucinated keys:** drop any verdict whose `key` matches no candidate; log
  the dropped count.
- **Coverage:** `coverage = matched / len(pool)`. If `coverage < 0.5`, treat the
  whole call as failed → full fail-open (neutral keep-all), rather than silently
  half-judging the pool.
- **Unmatched candidates** (key the model omitted, above the coverage floor)
  default to `keep=True, relevance=5.0`.

Public API:
```python
def judge_relevance(candidates: list[dict], report: Report) -> dict[str, dict]:
    """Return {synthetic_key: {"relevance": float, "keep": bool, "reason": str}}
    where synthetic_key is 'c{i}' for candidates[i]. Never raises. On any failure
    (no client, raise, malformed output, max_tokens truncation, coverage < 0.5)
    returns neutral keep-all verdicts for the whole pool (relevance 5.0)."""
```

### 3. `discover()` integration + blend ranking (`sources.py`)

New stage after `_merge_dedup_sort`, gated by `relevance_filter`. The judge call
is 15–30s, so it runs under the **existing heartbeat machinery**
(`_heartbeat`/`stop_event`, `sources.py:226-243`) which emits a bare `report()`
~every 2s to keep the stall-timer fresh — a single `report()` before a 30s
blocking call would otherwise trip the stall warning:

```python
pool = _merge_dedup_sort(pool)
if _relevance_enabled():                      # reads channel.yaml relevance_filter
    report("discover", "judging relevance…", None)
    verdicts = judge_relevance(pool, report)  # wrapped in the 2s heartbeat
    pool = _apply_relevance(pool, verdicts)   # drop !keep, annotate, blend-sort
report("discover", f"found {len(pool)} candidates", 1.0)
```

`_apply_relevance(pool, verdicts)`:
- drops candidates whose verdict is `keep == false`
- annotates survivors with `relevance`, `relevance_reason`, `final_score`
- sorts DESC by `final_score`, tiebroken by `num_comments` (see below)

**Blend formula** (relevance primary, engagement booster/tiebreak):
```python
final_score = relevance * 10.0  +  norm_engagement * 3.0
#             ^ 0..100 dominant      ^ 0..30 lift
```

**Engagement normalization (must-fix — floor at zero; Reddit scores go negative).**
`_parse_count` can return negatives (`"-5" → -5`), and a negative pool-max would
flip every sign. Normalize on a floored basis, routing the scalar through
`_parse_count` (scrape path carries `score` as a string like `"1.2k"`):
```python
pos      = lambda c: max(0, _parse_count(c.get("score")))
max_pos  = max((pos(c) for c in survivors), default=0)
norm_eng = (pos(c) / max_pos) if max_pos > 0 else 0.0   # guaranteed in [0,1]
```
All-zero and all-negative pools both fold to `norm_eng = 0.0` for everyone →
ordering falls back to relevance alone.

**Sort key / tiebreak.** `final_score` ties realistically (same relevance + zero
engagement → identical `50.0`). Sort key is `(-final_score, -num_comments)` so
the engagement-secondary signal still breaks ties, matching the spirit of
today's `(score, num_comments)` ordering.

## Data flow

- Input: `sources` dict (unchanged Screen-1 contract) → scraped candidate dicts.
- The judge adds three keys to each surviving candidate dict:
  `relevance: float`, `relevance_reason: str`, `final_score: float`.
- Output: a `keep`-filtered, `final_score`-DESC list. TUI consumes it exactly as
  today; the Candidates/Setup screens MAY later surface `relevance_reason`
  (not required by this spec).

## Error handling — FAIL OPEN (non-negotiable)

Discovery must NEVER return an empty list because the judge broke. Every failure
mode degrades to "keep everything, neutral relevance":

| Failure | Behavior |
|---------|----------|
| No API key AND no `claude` CLI | keep all, relevance = neutral (5.0), warn |
| LLM call raises / times out | keep all, neutral, warn |
| Malformed / non-JSON LLM output | keep all, neutral, warn |
| `max_tokens` truncation (`stop_reason`) | treat as failure → keep all, neutral, warn |
| Coverage `< 0.5` (too few verdicts matched) | treat as failure → keep all, neutral, warn |
| A verdict key matching no candidate | drop that verdict, log dropped count |
| A candidate key missing from verdicts (above coverage floor) | that candidate defaults keep + neutral |
| Per-field bad value (out-of-range / non-numeric / null) | clamp/default that field; never raise |
| `channel.yaml` missing | `relevance_filter` = False → today's behavior |
| `channel.yaml` malformed (YAML/OS error) | treated as `{}` → `relevance_filter` = False |
| `channel.yaml` present but `relevance_filter` key absent | defaults False (filter off, fail-safe) |
| Empty candidate pool | no-op, return `[]` |

Neutral score = 5.0 (mid-scale) so a fail-open pool still blends sensibly with
engagement and order is stable.

**Fail-open output shape.** A fail-open run still annotates survivors with the
three keys (`relevance=5.0`, `relevance_reason="fail-open"`, `final_score`) and
blend-sorts them. This is intentionally DIFFERENT from the kill-switch path
(`relevance_filter:false`), which bypasses `_apply_relevance` entirely and leaves
the pool in its original `_merge_dedup_sort` order with no added keys. The two
paths therefore produce different candidate dicts — only the kill-switch path is
"byte-identical to today."

**`_relevance_enabled()` — exact contract** (mirrors the `or {}` guard used at
`prefilter.py:221` / `make_carousel.py:313`, since `yaml.safe_load` of an
empty/all-comments file returns `None`):
```python
def _relevance_enabled() -> bool:
    try:
        cfg = (yaml.safe_load(CHANNEL_YAML.read_text()) or {}) if CHANNEL_YAML.exists() else {}
    except (OSError, yaml.YAMLError):
        cfg = {}
    return bool(cfg.get("relevance_filter", False))
```

## Testing (`tests/test_relevance.py`, mirroring `test_ranking.py`)

Verdict round-trip & normalization:
- `judge_relevance` with stubbed client → parses verdicts, maps by **synthetic key**.
- `id=""` collisions across candidates don't drop verdicts (keyed on `c{i}`, not `id`).
- Hallucinated keys in the response are ignored (dropped, logged).
- Low coverage (`< 0.5` matched) → full fail-open neutral-keep-all.
- `relevance` of `11` / `-3` / `"high"` / `null` each → clamped or neutral, in `[0,10]`.
- `{keep:true}` with no relevance → kept @ 5.0; `{relevance:7}` with no keep → kept (default True) @ 7.
- `max_tokens` truncation (stubbed `stop_reason="max_tokens"`) → full fail-open, no half-applied verdicts.

Fail-open (never empty, never raise):
- Stubbed client raises → all kept, neutral score, no exception.
- A candidate key the model omitted (above coverage floor) → keep + neutral.

Apply / blend / order:
- `keep: false` → candidate dropped by `_apply_relevance`.
- Blend: high-relevance/low-upvote post outranks low-relevance/viral post.
- Engagement normalization: all-zero pool AND all-negative-score pool → `norm_eng=0` for all, order falls back to relevance alone (guards divide-by-zero AND sign-flip).
- Tiebreak: equal `final_score` → higher `num_comments` ranks first.

Config gating:
- `relevance_filter: false` → `discover()` output **byte-identical to the current
  `(score, num_comments)`-sorted baseline** (regression guard; assert against the
  real engagement_key baseline, and that `_apply_relevance` is fully bypassed).
- `channel.yaml` present but no `relevance_filter` key → filter off.
- Malformed / missing `channel.yaml` → filter off, no throw.

## Constraints

- **No new dependencies** — reuses the `anthropic` SDK + `claude` CLI already
  used by `ranking.py` / `auto_draft.py`.
- One LLM call per discovery run (batched), ~15–30s; acceptable per user.
- The kill switch (`relevance_filter: false`) preserves today's behavior exactly,
  enabling A/B and offline/test runs.
- `channel.yaml` **must be created and committed** as part of implementation —
  the feature is OFF when the file is absent, so the shipped `relevance_filter:
  true` default only takes effect once the file exists at repo root. Confirmed
  not gitignored.

## Out of scope (YAGNI)

- Independent media download (user downloads manually).
- A separate "Filtering…" TUI screen (heartbeat on the existing discovery
  progress is enough).
- Keyword pre-gate before the LLM (user chose LLM-from-the-start; can be added
  later as a token optimization if pools get large).
- Surfacing `relevance_reason` in the TUI (data is carried; UI is a follow-up).

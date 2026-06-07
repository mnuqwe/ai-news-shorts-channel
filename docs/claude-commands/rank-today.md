---
description: Rank today's prefiltered AI-news candidates and pick the top 3 with originality angles
---

Run the prefilter, then score the survivors. The prefilter is deterministic Python (no LLM); your job is the editorial layer on top of it.

## Step 1: Run the prefilter

```bash
cd ~/Desktop/workspace-hub/personal/ai-news-shorts-channel && .venv/bin/python scripts/prefilter.py
```

This reads `data/raw/$(date +%F).jsonl` (Layer 1 output), applies hard filters (freshness, tier allowlist, AI/ML keyword gate, crypto/finance exclusion, posted-history dedup, title-Jaccard dedup), caps at 30 items, and writes `data/filtered/$(date +%F).json`.

If the script logs `WARNING raw file not found at <path>; nothing to filter`, stop and tell the operator to run `/ingest-today` first.

If `data/filtered/$(date +%F).json` exists but is `[]` (empty array), stop and report: "0 candidates survived prefilter today — review `data/layer2/run_health.json` for which stage culled them. No `data/ranked/` written."

## Step 2: Read the filtered candidates

Read `data/filtered/$(date +%F).json`. It is a JSON array of up to 30 `filtered-item` objects with this shape:

```json
{
  "id": "8b460878f8ae3a1ac7aa11efb8051d16",
  "source": "x",
  "source_handle": "@AnthropicAI",
  "url": "https://x.com/AnthropicAI/status/...",
  "title": "...",
  "body": "...HTML-cleaned, truncated to ~1500 chars...",
  "author": "Anthropic",
  "posted_at": "2026-06-05T19:27:21+00:00",
  "ingested_at": "2026-06-06T18:37:16.436802+00:00",
  "tier": 1,
  "freshness_hours": 35.4,
  "prefilter_score": 6.7,
  "has_visual_signal": true,
  "near_duplicate_top_jaccard": 0.42
}
```

Fields you should pay attention to when scoring:
- `tier` — 1 = lab/top-researcher, 2 = aggregator/curator, 3 = community (Reddit/HN), 4 = arXiv-raw
- `freshness_hours` — lower is better
- `has_visual_signal` — true if title/body has a benchmark name, percentage, model-size token, or media URL
- `near_duplicate_top_jaccard` — how similar this title is to something we've already posted in the last 7 days (high values = stale topic)

## Step 3: Score each item

Score every item in the filtered list on a 1-10 scale using this rubric:

```
9-10: major-lab release, novel benchmark, clean visual, strong operator-commentary wedge
7-8 : meaningful research drop OR strong-creator post with screenshot-able core
5-6 : interesting but commodity (already covered by 5+ other channels today)
1-4 : weak signal, recycled, or no visual hook
```

Priors:
- Tier-1 sources start with **+1**
- Tier-4 (arXiv-raw) start with **-1** (raw papers usually need more curation than IG-shorts time allows; promote only if visual hook is genuinely strong)
- High `near_duplicate_top_jaccard` (≥ 0.6) → subtract 1; we've covered the topic recently

Hard guardrails when writing the `reason` field:
- Ground every `reason` in text actually present in the item's `title` or `body`. Do not invent benchmark numbers, pricing, prices, partnerships, or quotes.
- If the item's text doesn't justify a score ≥ 6, do not stretch — score it honestly.

## Step 4: YouTube Inauthentic Content compliance check

For every item you keep, generate an `originality_angle` and `recommended_commentary_seed`. Then apply this check:

- `originality_angle` MUST be a take, not a paraphrase. It is the operator's commentary wedge, not a restatement of what the source said.
- `recommended_commentary_seed` MUST add a perspective the source itself does not provide (e.g., second-order implication, contrarian framing, "what this means for a builder/buyer/competitor", historical analogue).
- If you cannot generate an angle that is genuinely distinct from the source's own framing, set `inauthentic_content_risk: "high"`. Do not fake originality.
- Otherwise: `"low"` if the angle is a clear, defensible operator take; `"medium"` if the angle is plausible but thin.

This matters because YouTube's Inauthentic Content policy (and Instagram's similar rules) penalize accounts that re-post source material without meaningful original commentary. Flagging `high` here lets the operator decide to skip the item rather than burn drafting time on something that won't survive Layer 3's originality gate.

## Step 5: Write the top 3 to disk

Sort all scored items by `score DESC` (ties broken by lower `freshness_hours`, then higher `tier` priority i.e. tier 1 before tier 4). Take the **top 3**.

If fewer than 3 items have `score >= 6.0`, take all items with `score >= 5.0` and add a top-level note in your chat digest: "low_yield: only N items cleared score 5.0 today." Still write whatever you have (even if it's 1 or 2 items) to `data/ranked/$(date +%F).json`.

The output file is a JSON array of `ranked-item` objects with this exact shape:

```json
{
  "id": "8b460878f8ae3a1ac7aa11efb8051d16",
  "source": "x",
  "source_handle": "@AnthropicAI",
  "url": "https://x.com/AnthropicAI/status/...",
  "title": "...",
  "body": "...",
  "posted_at": "2026-06-05T19:27:21+00:00",
  "tier": 1,
  "freshness_hours": 35.4,
  "prefilter_score": 6.7,

  "score": 8.7,
  "reason": "First major-lab post of the week tying a frontier model to a measurable scientific task; clean visual hook in NMR figure.",
  "originality_angle": "Frame as 'general models eating specialized scientific software' — concrete, defensible, novel commentary wedge.",
  "recommended_commentary_seed": "When a general LLM beats specialist NMR tools, the moat shifts from algorithm to data — here's why that matters for you.",
  "suggested_format": "single_screenshot",
  "inauthentic_content_risk": "low"
}
```

Field rules (must match exactly):

- `score`: integer or float in `[1.0, 10.0]`. Half-points allowed.
- `reason`: 1 sentence, ≤ 30 words, must reference text from the item's `title` or `body`.
- `originality_angle`: 1 sentence. The wedge for operator commentary. Not a paraphrase.
- `recommended_commentary_seed`: 10-25 words of voiceover seed.
- `suggested_format`: exactly one of `"single_screenshot"`, `"carousel_3"`, `"talking_head"`, `"chart_callout"`.
- `inauthentic_content_risk`: exactly one of `"low"`, `"medium"`, `"high"`.

Carry through every input field unchanged (`id`, `source`, `source_handle`, `url`, `title`, `body`, `posted_at`, `tier`, `freshness_hours`, `prefilter_score`). Drop the prefilter-internal fields `has_visual_signal`, `near_duplicate_top_jaccard`, `author`, `ingested_at` from the ranked output.

Write the array to `data/ranked/$(date +%F).json` (overwrite if exists). Make sure the parent directory `data/ranked/` exists; create it if not.

Before declaring the file written, re-read it and confirm it parses as valid JSON. If parsing fails, do not claim success — report the error and stop.

## Step 6: Display a digest in chat

Echo a scannable summary. Format:

```
Ranked N items today. Top 3:

1. [score] @source_handle — title (truncated to 80 chars)
   reason: <one sentence>
   angle: <originality_angle>
   risk: <low|medium|high>

2. [score] ...

3. [score] ...
```

Keep it tight. The operator should be able to triage in 30 seconds.

If `low_yield` applies, prepend: `low_yield: only N items cleared score 5.0 today.`

If any of the top 3 has `inauthentic_content_risk: "high"`, surface that prominently — those are candidates the operator should consider skipping.

## Step 7: Hand off

End with this line, verbatim:

```
Next step: run /draft-top-3 when ready
```

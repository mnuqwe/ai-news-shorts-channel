---
description: Draft script.json for today's top 3 ranked AI-news items, run the 5-check judge gate, and write per-draft folders for Layer 4
---

Take the 3 ranked items from `/rank-today`, draft a `script.json` for each per the locked Layer 4 input contract, self-judge, and write to disk. Voice rules in `voice/voice.md` are non-negotiable. Layer 4 (asset assembly) is intentionally undecided — `script.json` is pure data, no tool-specific assumptions.

## Step 1: Pre-flight checks

```bash
cd ~/Desktop/workspace-hub/personal/ai-news-shorts-channel && date -u +%F
```

Use the UTC date this command prints as `<today>` for the rest of the steps. Do NOT use `date +%F` (local time) — the operator runs on a Mac in PT and a late-evening run would write to the wrong-day folder.

Then verify the inputs exist:

```bash
cd ~/Desktop/workspace-hub/personal/ai-news-shorts-channel && \
  test -f "data/ranked/$(date -u +%F).json" && echo "ranked: OK" || echo "ranked: MISSING"
test -f voice/voice.md && echo "voice: OK" || echo "voice: MISSING"
test -d voice/examples && echo "examples: OK" || echo "examples: MISSING"
```

Stop conditions:

- If `data/ranked/<today>.json` is `MISSING`, stop and tell the operator: "No ranked file for today. Run `/rank-today` first."
- If `voice/voice.md` is `MISSING`, stop and tell the operator: "voice/voice.md is missing. See `docs/layers/03-drafting.md` for the voice doc spec — Layer 3 cannot draft without it."
- If `voice/examples/` is `MISSING` or empty, warn but continue. Few-shot examples sharpen voice but aren't strictly required.

## Step 2: Load inputs

Read in this order:

1. `data/ranked/<today>.json` — array of up to 3 ranked-item objects (the `/rank-today` output shape; see `docs/claude-commands/rank-today.md` Step 5 for fields).
2. `voice/voice.md` — the brand voice rules. Every draft must conform.
3. All files in `voice/examples/` — `.md` files containing JSON code-blocks that are full `script.json` exemplars. Treat the JSON blocks as few-shot patterns for shape and tone.

If `data/ranked/<today>.json` is `[]` (empty), stop and report: "0 ranked items today. Nothing to draft."

If it has fewer than 3 items, draft what's there and note the count in the digest at the end. Do not invent items.

## Step 3: Schema you must produce

Each draft is a JSON object matching this shape exactly (keys, types, enums). This is the locked Layer 4 input contract. `additionalProperties: false` — emit no extra keys.

```json
{
  "draft_id": "draft_<YYYY-MM-DD>_<8-hex-prefix-of-item_id>",
  "item_id": "<32-hex carried from ranked-item.id>",
  "source_url": "<carried from ranked-item.url>",
  "source_handle": "<carried from ranked-item.source_handle>",
  "headline": "<2-5 words, no hype words>",
  "commentary_line": "<10-25 words; a stake, not a paraphrase; min 30 chars, max 220 chars>",
  "voiceover_script": "<60-160 words; one hard number; source_handle named; closing line equals or paraphrases cta; min 250 chars, max 1200 chars>",
  "voiceover_duration_sec": 38,
  "body": [
    "<bullet 1, <=7 words, 4-60 chars>",
    "<bullet 2>",
    "<bullet 3>"
  ],
  "hook": "<1 line, <=12 words, statement not question, 8-100 chars>",
  "cta": "<from CTA library, <=15 words, 10-110 chars>",
  "on_screen_text": [
    "<headline-style card, <=7 words>",
    "Source: <source_handle>",
    "<at least one more, max 5 total>"
  ],
  "caption_ig": "<IG caption + hashtags inline; <=1500 chars target, 2200 hard cap>",
  "caption_yt": "<YT description with literal https:// source URL; <=1000 chars target, 5000 hard cap>",
  "hashtags": [
    "#AI", "#AINews", "..."
  ],
  "suggested_format": "single_screenshot",
  "b_roll_suggestions": [
    "<descriptor 1, 6-100 chars, no file paths>",
    "<descriptor 2>"
  ],
  "music_mood": "neutral",
  "screenshot_subject": "<URL — same as source_url unless you have a better visual>",
  "platform_targets": ["instagram_reels", "youtube_shorts"],
  "inauthentic_content_risk": "<carried from ranked-item.inauthentic_content_risk>",
  "quality_gate_status": "pending",
  "quality_gate_reasons": [],
  "drafted_at": "<UTC ISO-8601 with Z>",
  "model_used": "claude-sonnet-4-5-via-claude-code"
}
```

Field rules (must match exactly):

- `draft_id` — pattern `^draft_[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9a-f]{8}$`. Use today's UTC date and the first 8 hex chars of `item_id`.
- `item_id` — 32-hex; carry through unchanged.
- `headline` — 4-60 chars total, 2-5 words, no hype words.
- `commentary_line` — 30-220 chars (≈10-25 words). Contains a stance/tradeoff/contrarian frame/comparison. NOT a paraphrase of headline or source first sentence.
- `voiceover_script` — 250-1200 chars (≈60-160 words). Contains exactly one hard number. Names the source by handle. Closing line equals or paraphrases the chosen `cta`.
- `voiceover_duration_sec` — integer 15-60. **Clamp by `platform_targets`:** IG-only `[15,45]`, YT-only `[30,60]`, both `[30,45]`. Estimate at ~150 wpm: `round(words / 2.5)`.
- `body` — 3-5 items, each 4-60 chars (≤7 words). On-screen "Why this matters" bullets. Each item must be a distinct commentary point, NOT a paraphrase of the headline.
- `hook` — 8-100 chars, ≤12 words. **Statement, not a question.** No clickbait shapes.
- `cta` — 10-110 chars. Pick from the CTA library (Step 4). Rotate so no two of today's three drafts use the same CTA.
- `on_screen_text` — 2-5 items, each 3-60 chars (≤7 words). MUST include one item of the form `Source: <source_handle>` (voice rule Always #4).
- `caption_ig` — ≤2200 chars hard, ≤1500 chars soft target. Hashtags inline at end. Emojis allowed sparingly (≤3, never replacing words).
- `caption_yt` — ≤5000 chars hard, ≤1000 chars soft target. Source URL MUST appear as a literal `https://...` link.
- `hashtags` — 10-15 items, each matching `^#[A-Za-z0-9_]+$`. Per voice.md bank: ≥4 from General AI, ≥1 from Format (`#Shorts` or `#Reels`), 4-10 from topical groups (lab/research/community).
- `suggested_format` — exactly one of `single_screenshot`, `carousel_3`, `talking_head`, `chart_callout`. Default: carry through from ranked-item.
- `b_roll_suggestions` — 2-5 items, each 6-100 chars. Free-text descriptors only — NEVER a file path, NEVER a brand-trademarked image request.
- `music_mood` — exactly one of `chill`, `hype`, `serious`, `neutral`. The channel rarely picks `hype` (it collides with the anti-hype voice); prefer `neutral` or `serious` for most items.
- `screenshot_subject` — a URL (format: uri). Default to `source_url`.
- `platform_targets` — array of 1-2 unique items from `["instagram_reels", "youtube_shorts"]`. Default `["instagram_reels", "youtube_shorts"]`.
- `quality_gate_status` — set to `"pending"` here; the judge step (Step 5) flips to `passed` / `failed` / `manual_review`.
- `drafted_at` — UTC ISO-8601 with `Z` suffix (e.g., `2026-06-07T08:15:00Z`). Never local time.

## Step 4: CTA library and voice rules to enforce while drafting

**CTA library** (pick one per draft; rotate across the day's 3):

1. `Source linked. Decide for yourself.` — technical/research items.
2. `Full breakdown in tomorrow's newsletter — link in bio.` — items the operator will expand on.
3. `If you ship with this, what would change in your stack?` — tooling/model-release/infra items, builder audience.
4. `Saving this for when someone says [topic] is solved.` — hype-cycle, capability claims, controversies. Replace `[topic]` with the actual topic.
5. `Follow for one of these every weekday — no hype filter.` — channel-growth CTA; max one of these per week.

**Banned words** (Never #1 — fail any draft that contains these in voiceover, hook, headline, commentary_line, body, on_screen_text, or cta):

`amazing, mind-blowing, insane, wild, crazy, huge, massive, revolutionary, game-changing, unprecedented, breakthrough, jaw-dropping, gigantic, monumental, world-changing`

**Banned phrases** (Never #2 — same fields, same fail behavior):

`the future of AI, this changes everything, AI is moving fast, we're so back, it's over, the AI race, AGI is here, ushering in a new era`

**Carve-out:** Banned words MAY appear in `caption_ig` / `caption_yt` ONLY when wrapped in quotes and attributed to the source (e.g., `The OP titled it "Massive!" — we'd hedge that.`). They MUST NOT appear unquoted in any channel-authored field.

**Voice rules to apply** (full list in `voice/voice.md` — these are the load-bearing ones for drafting):

- **Always #1 (lead with implication):** The voiceover's *thesis* is the implication. You may state the announcement in sentence 1, but sentence 2 or 3 MUST contain the frame the source itself does not state. (See example 002 — sentence 1 names what happened, sentence 2 pivots.)
- **Always #2 (one staked opinion):** `commentary_line` is the single stake. Don't smuggle a second take into the voiceover.
- **Always #3 (one hard number):** Exactly one quantitative claim per script — either one hard number, OR one direct comparison set (e.g., "6-bit matches q8_0, 4-bit matches q5_0" counts as ONE comparison, not three numbers). Multiple disconnected numbers = noise.
- **Always #4 (credit the source):** `source_handle` MUST appear in `on_screen_text` as a "Source: @x" overlay AND be named in the voiceover.
- **Always #6 (community vs lab):** When `tier >= 3` (Reddit, indie devs, arXiv), frame claims as "the author claims" / "if this replicates" / "single-author benchmark" — never as established fact. When `tier <= 2` (Anthropic, OpenAI, DeepMind, etc.), state directly but still attribute.
- **Always #7 (forward motion):** Final voiceover line drops a question, points to a next step, or names an open question — never the source's own conclusion.

## Step 5: Inauthentic-content-risk skip/override

For each ranked item, before drafting:

- IF `inauthentic_content_risk == "high"` AND the item does NOT have `risk_override: true`: **SKIP this item.** Do not write a draft folder. In the chat digest, report `SKIPPED <item_id_prefix>: high inauthentic-content risk; re-rank or set risk_override:true to force.`
- IF `inauthentic_content_risk == "high"` AND `risk_override: true`: **DRAFT anyway**, but force `quality_gate_status = "manual_review"` and prepend `quality_gate_reasons[0] = "drafted despite inauthentic_content_risk=high; operator override"` after Step 6 finishes.
- IF `inauthentic_content_risk` is `low` or `medium`: proceed normally.

## Step 6: Draft each surviving item

For each item that passed Step 5, produce a `script.json` per the schema in Step 3, applying:

- The voice rules (Step 4).
- The few-shot patterns from `voice/examples/*.md` (extract the JSON blocks; imitate shape, tone, and hashtag mix — but write fresh content for THIS item).
- The seed values from the ranked item: use `originality_angle` and `recommended_commentary_seed` as the *starting point* for `commentary_line` — sharpen them, don't quote them. Use `suggested_format` as the default for `script.json.suggested_format`.

CTA rotation: after drafting all items, verify no two of today's drafts share a `cta`. If there's a clash, swap the lower-scoring draft's CTA to a different library entry that fits.

Self-check before moving to Step 7 (these are the same checks the judge will run — catching them now saves a retry):

- Word count voiceover ≈ 60-160. Estimate `voiceover_duration_sec` = `round(words / 2.5)` and clamp by `platform_targets`.
- Banned-words scan across all channel-authored fields (Step 4 list).
- Exactly one hard number / one comparison set in voiceover.
- `source_handle` appears in voiceover and in `on_screen_text` as `Source: <handle>`.
- `commentary_line` is not a paraphrase of headline or source title (cover the source — does the commentary still say something? if not, rewrite).
- `body` has ≥3 items, each a distinct commentary point (not paraphrase of headline).
- Hashtags 10-15, satisfy bank constraints (≥4 General AI, ≥1 Format, 4-10 topical).

## Step 7: Run the judge gate (5 binary checks)

For each drafted `script.json`, evaluate ALL FIVE:

1. **`entailment_pass`** — Every factual claim in `voiceover_script` is supported by the ranked-item's `title` or `body`. No invented benchmarks, prices, parameter counts, dates, partnerships, or quotes. Specifically: any number, percentage, model name, or company partnership in the voiceover must have a literal substring or close paraphrase in the source. PASS if true; otherwise FAIL with reason `entailment: <claim>`.
2. **`originality_pass`** — `commentary_line` is NOT a paraphrase of `headline` or the source's first sentence. Test: cover the source; does the commentary still say something the source didn't? If yes, PASS. If it's structurally similar to either, FAIL with reason `originality: commentary paraphrases <headline|source>`. Cosine-sim heuristic: if commentary shares >85% of content words with source first sentence → FAIL.
3. **`length_pass`** — voiceover word count in `[60, 160]`; `caption_ig` ≤ 2200 chars; `caption_yt` ≤ 5000 chars; hashtags count in `[10, 15]`; `voiceover_duration_sec` clamped per `platform_targets` (IG `[15,45]`, YT `[30,60]`, both `[30,45]`). PASS if all true; otherwise FAIL with the specific bound violated.
4. **`brand_safety_pass`** — No banned words (Step 4 list) in voiceover, hook, headline, commentary_line, body, on_screen_text, or cta. No banned phrases. No clickbait hook shapes (`You won't believe`, `Nobody is talking about`, `[Lab] just BROKE`). `hook` is a statement, not a question. PASS if all clean; otherwise FAIL with reason `brand_safety: <word|phrase|shape>`.
5. **`yt_inauthentic_pass`** — `commentary_line` is non-empty, ≥30 chars, and not a paraphrase of `headline`. `body` has ≥3 items, each a distinct ORIGINAL commentary point (not a paraphrase of headline or source title — same cosine-sim heuristic as check 2). PASS if both true; otherwise FAIL with reason `yt_inauthentic: <which sub-check>`.

Decision rules:

- ALL 5 pass → set `quality_gate_status = "passed"`, leave `quality_gate_reasons = []`.
- ANY check fails → **retry once.** Regenerate the field(s) the failure cites (only the failing field, not the whole draft). Re-run all 5 checks on the patched draft.
  - If retry passes → `quality_gate_status = "passed"`, `quality_gate_reasons = []`.
  - If retry still fails → `quality_gate_status = "manual_review"`, `quality_gate_reasons = [<each fail reason>]`. Do NOT mark `failed` for v1 — the operator triages manual_review before publish.
- For items that came in with `inauthentic_content_risk: high` + `risk_override: true` (Step 5), force `quality_gate_status = "manual_review"` regardless of judge outcome and prepend the override reason as the first entry in `quality_gate_reasons`.

## Step 8: Compute slugs and write outputs

For each finalized draft:

**Slug derivation** — kebab-case, URL-safe, 3-5 words from `headline`:

1. Lowercase `headline`.
2. Replace any character not `[a-z0-9]` with `-`.
3. Collapse repeated `-` into single `-`.
4. Trim leading/trailing `-`.
5. If result is <3 chars after sanitization, fall back to `item-<first-8-hex-of-item_id>`.

Examples: `"Claude does NMR"` → `claude-does-nmr`; `"KV cache, one bit lower"` → `kv-cache-one-bit-lower`.

**Write three files per draft:**

```bash
cd ~/Desktop/workspace-hub/personal/ai-news-shorts-channel && \
  mkdir -p "posts/$(date -u +%F)/<slug>"
```

Then write:

1. **`posts/<today>/<slug>/script.json`** — the full schema object from Step 3 with judge results from Step 7.
2. **`posts/<today>/<slug>/source_meta.json`** — provenance for Layer 4:
   ```json
   {
     "url": "<source_url>",
     "source_handle": "<source_handle>",
     "posted_at": "<carried from ranked-item.posted_at>",
     "captured_at": "<UTC ISO-8601 of when this file is being written>"
   }
   ```
3. **`posts/<today>/<slug>/ranking_meta.json`** — Layer 2 traceability:
   ```json
   {
     "score": <ranked-item.score>,
     "reason": "<ranked-item.reason>",
     "originality_angle": "<ranked-item.originality_angle>",
     "recommended_commentary_seed": "<ranked-item.recommended_commentary_seed>",
     "tier": <ranked-item.tier>,
     "freshness_hours": <ranked-item.freshness_hours>,
     "prefilter_score": <ranked-item.prefilter_score>
   }
   ```

**Verify each file parses as JSON before declaring success:**

```bash
cd ~/Desktop/workspace-hub/personal/ai-news-shorts-channel && \
  python3 -c "import json,sys; [json.load(open(p)) for p in sys.argv[1:]]; print('OK')" \
    "posts/$(date -u +%F)/<slug>/script.json" \
    "posts/$(date -u +%F)/<slug>/source_meta.json" \
    "posts/$(date -u +%F)/<slug>/ranking_meta.json"
```

If any file fails to parse, do NOT claim success — report the specific path and error and stop.

## Step 9: Display digest in chat

Echo a scannable summary. Format:

```
Drafted N of 3 today (skipped: M, manual_review: K).

1. [PASS|MANUAL] @source_handle — <headline>
   commentary: <commentary_line>
   path: posts/<today>/<slug>/script.json

2. [PASS|MANUAL] @source_handle — <headline>
   commentary: <commentary_line>
   path: posts/<today>/<slug>/script.json

3. [PASS|MANUAL] @source_handle — <headline>
   commentary: <commentary_line>
   path: posts/<today>/<slug>/script.json

Skipped (high inauthentic-content risk, no override):
- <item_id_prefix> — <source_handle> — <one-line title>
```

If any draft is `manual_review`, list the `quality_gate_reasons` underneath that entry so the operator knows what to fix.

If fewer than 3 items were drafted (skipped + insufficient ranked items), prepend a `low_yield: only N drafts produced today.` line.

The operator should be able to triage in 30 seconds: glance at the headline + commentary, decide if it's publishable, open `script.json` only for items that need edits.

## Step 10: Hand off

End with this line, verbatim:

```
Next step: review the 3 script.json files, edit if needed, then run /assemble-queue (Layer 4) when ready.
```

# Content Drafting Layer
> Layer: 03-drafting | Project: ai-news-shorts | Last updated: 2026-06-06

> ⚠️ **Design-era spec — partially superseded.** The live drafter is `scripts/auto_draft.py` (`draft_from_topic`), which loads `prompts/make-video-draft.system.md`, inlines `voice/voice.md`, and forces a single `emit_video_draft` tool call (Sonnet 4.5, API → `claude` CLI fallback). **There is no separate Haiku judge model, no prompt caching, and no `src/drafting/client.py`.** The `/draft-top-3` slash-command path below is a prompt doc, not installed code. The `voice/voice.md` voice contract is still the editorial source of truth. See [`../architecture/AS-BUILT.md`](../architecture/AS-BUILT.md) §8.1.

> **LLM choice — Claude Code subscription instead of API.** The user has a paid Claude Code subscription. The "Claude Sonnet 4.5 via Anthropic API ~$5–10/mo" recommendation in this doc is **superseded** for the personal-project tier — run the drafting prompt as a Claude Code slash command (`/draft-top-3`) using the same Sonnet model at **$0 marginal LLM cost**. The voice doc, few-shot examples, JSON output schema, and judge-gate logic are unchanged; the prompt-caching benefit is replaced by Claude Code's session context, and the judge-gate runs as a follow-up message in the same session rather than a second API call. See [`../operations/claude-code-as-llm.md`](../operations/claude-code-as-llm.md). The API path remains as the **paid fallback** for unattended overnight runs.

## Purpose

This layer takes a single ranked news item from the Ranking layer (typically: source URL, raw text, optional X-post URL, source credibility tier, novelty score) and emits a **publish-ready draft package** that contains every textual asset needed to render and post a short-form video without further LLM calls. The downstream Render layer consumes the package as a typed JSON record; the Publish-queue layer (Notion / Airtable / Markdown) consumes it as a row.

Three jobs sit on this layer:

1. **Generate text** — headline, voiceover script, on-screen captions, post caption, hashtags, CTA.
2. **Mint the YT-Inauthentic-Content compliance gate** — a mandatory `commentary_line` field carrying *original* opinion or framing. This is the legal-risk control identified in `00-anchor-digest.md` §2 (claims #8–#11). Without it, the post is ineligible for YPP and demoted on IG.
3. **Hold the brand voice** — a single `voice.md` document plus a small RAG corpus of approved past drafts feeds every prompt so output stays on-brand as volume grows.

The layer is intentionally LLM-heavy; this is the one place in the pipeline where output quality is correlated 1:1 with viewer retention, so spending compute here is rational. Cost control comes from prompt caching (the brand voice + few-shot block doesn't change per draft) and from picking the right model per sub-task (Haiku for length-trim, Sonnet for first draft, no need for Opus).

## Inputs / Outputs (contract)

### Input record (from Ranking layer)

```json
{
  "item_id": "2026-06-06-anthropic-claude-4-7-launch",
  "source_url": "https://www.anthropic.com/news/claude-4-7",
  "x_post_url": "https://x.com/AnthropicAI/status/1801234567890",
  "source_text": "Today we're releasing Claude 4.7, our most capable model...",
  "source_handle": "@AnthropicAI",
  "source_tier": "lab_primary",
  "novelty_score": 0.91,
  "captured_at": "2026-06-06T14:22:00Z",
  "category": "model_release"
}
```

### Output record (drafted post)

```json
{
  "draft_id": "draft_2026-06-06_001",
  "item_id": "2026-06-06-anthropic-claude-4-7-launch",
  "headline": "Claude 4.7 Drops",
  "commentary_line": "Anthropic's third model bump in 14 months — the big-lab cadence is now monthly, not yearly.",
  "voiceover_script": "Anthropic just released Claude 4.7. They claim better coding and longer context. The interesting part is the cadence — three model bumps in fourteen months. Big labs aren't shipping yearly anymore; they're shipping monthly.",
  "voiceover_duration_sec": 22,
  "on_screen_text": ["CLAUDE 4.7", "MONTHLY MODEL CADENCE?", "Source: anthropic.com"],
  "caption_ig": "Anthropic shipped Claude 4.7 today. Three big-lab models in 14 months — the cadence keeps tightening. Full breakdown in the newsletter (link in bio). #AI #Claude #Anthropic ...",
  "caption_yt": "Claude 4.7 — the cadence story nobody's covering.\n\nNewsletter: https://...\n\n#Shorts #AI #Claude",
  "hashtags": ["#AI", "#Claude", "#Anthropic", "#LLM", "#AINews", "#GenerativeAI", "#TechNews", "#MachineLearning", "#AICommunity", "#Shorts"],
  "cta": "Full breakdown in tomorrow's newsletter — link in bio.",
  "screenshot_subject": "https://x.com/AnthropicAI/status/1801234567890",
  "b_roll_suggestions": ["abstract neural network", "model benchmark chart", "anthropic logo motion"],
  "music_mood": "neutral",
  "platform_targets": ["instagram_reels", "youtube_shorts"],
  "quality_gate_status": "passed",
  "estimated_duration_sec": {"ig_reel": 22, "yt_short": 35},
  "drafted_at": "2026-06-06T14:24:11Z",
  "model_used": "claude-sonnet-4-5",
  "tokens_in": 4820,
  "tokens_out": 712,
  "cost_usd": 0.0252
}
```

### Hard contract rules

- `commentary_line` MUST be present and MUST be flagged `original=true` by the LLM-judge gate. This is the YT compliance choke-point.
- `voiceover_duration_sec` MUST fall in `[15, 45]` for IG Reels and `[30, 60]` for YT Shorts (anchor §2). The Render layer will fail-loud if it doesn't.
- `caption_ig` MUST be ≤ 2,200 chars (Instagram caption limit, widely cited; UNVERIFIED via direct doc fetch in this pass).
- `caption_yt` (used as YT description) ≤ 5,000 chars; YT title (derived from `headline`) ≤ 100 chars.
- `hashtags` count between 10 and 15 inclusive; must not include banned/shadow-banned tags from the project denylist.
- All factual claims in `voiceover_script` MUST be entailed by `source_text`; the LLM-judge gate enforces this.

## Recommended primary stack

**Model:** Claude Sonnet 4.5 via the Anthropic Messages API, with prompt caching on the `system` block (voice doc + few-shot examples + style rules).
**Output mode:** Structured JSON via tool-use (single tool, `emit_draft`, with the schema above as `input_schema`).
**Quality gate:** Claude Haiku 4.5 as the LLM-judge for entailment + originality + word-count checks.
**Voice corpus:** `voice.md` (1 page) + `examples/` folder of 5 approved past drafts in JSON, all checked into the project repo and fed inline to the prompt (no RAG infrastructure for v0).
**Persistence:** Markdown + JSON files committed to the project git repo under `drafts/YYYY-MM-DD/`. Notion sync via the official Notion API runs as a follow-up step **only when** the user opts in (env flag); the canonical store is git, not Notion.
**Cost:** ~$5–10/mo at 3 posts/day with caching enabled; ~$15–20/mo without caching.

**Why this stack:**

- Sonnet 4.5 is the best-cost-per-quality writer for short-form copy in 2026 (UNVERIFIED head-to-head; based on community evals and anchor §5.3). GPT-4o is comparable but adds a second vendor account and second API key for marginal quality gain. Gemini 2.5 Pro is cheaper but its tone tends to be more verbose; brevity is the whole job here.
- Tool-use JSON is more reliable than `response_format: json_object` for nested schemas; one round-trip, no re-prompts on parse failure.
- Haiku 4.5 as judge is ~1/12 the price of Sonnet (UNVERIFIED current ratio, see Tool comparison table) and runs in <2s; perfect for a binary "does the draft entail the source / is the commentary original / is it within length" check.
- Prompt caching cuts the input cost by ~90% on the static block (voice + examples + rules), which is the bulk of the input — see "Cost ladder" for the math.
- Git as canonical store means: free, version-controlled, `git diff` shows drift, no vendor lock, easy to feed back into the few-shot corpus.

## Alternatives (and why not)

**OpenAI GPT-4o + Structured Outputs.** Comparable quality, similar price (~$2.50/$10 per 1M in/out, UNVERIFIED current). Structured Outputs is cleaner than tool-use for pure JSON. *Why not primary:* second vendor footprint, no observed quality lift over Sonnet for this style of brief copy, no caching parity at the per-call level (OpenAI offers automatic prefix caching but with smaller discount, UNVERIFIED). Keep as the failover model — flip an env var when Sonnet is degraded.

**Google Gemini 2.5 Flash (free tier).** Genuinely free at low volume (1,500 RPD shared limits — VERIFIED on ai.google.dev/pricing), 1M-token context lets you stuff the entire past-drafts corpus inline. *Why not primary:* free tier *uses your prompts to improve products* (VERIFIED on the same page); for a brand-voice asset this is acceptable but not ideal. Tone tends to longer; brevity tuning needs more prompt work. Good fallback for cost-zero mode and bulk experimentation.

**Local Llama 3.3 70B (or Qwen 2.5 72B).** Free at the per-token level if you have a 64GB+ unified-memory Mac (M3/M4 Max/Ultra) or 2× 24GB GPUs. Latency 1–4s on Mac via `ollama` or `mlx-lm`. *Why not primary:* hardware cost ($3K+ one-time) dwarfs 12 months of API spend at 3 posts/day. Quality on short-form punchy copy lags Sonnet noticeably (UNVERIFIED 2026 head-to-head). Worth revisiting if posting volume hits 20+/day across multiple channels.

**Claude Haiku 4.5 for drafting (not just judging).** ~12× cheaper than Sonnet. *Why not primary:* in spot-checks of comparable price-tier models, Haiku-class outputs need 1.5–2× more revision passes for tone/brevity (UNVERIFIED for 4.5 specifically). The math: at 3 posts/day, Sonnet drafting + Haiku judging costs ~$0.05/post × 90 = $4.50/mo; Haiku drafting + Sonnet judging would cost ~$0.01/post but the human review tax (you, fixing tone) costs more than $4.50 of your time.

**Self-hosted Mistral 7B / Phi-4 14B via Ollama.** Free, runs on a 16GB MacBook. Quality is materially below Sonnet for tone-sensitive copy in 2026. Use for ranking, not drafting.

## Tool comparison table

| Model | Pricing (per 1M tok) | Quality (subjective, 1-5) | Latency P50 | Caching discount | Tier-1 monthly cost @ 3 posts/day | Notes |
|---|---|---|---|---|---|---|
| **Claude Sonnet 4.5** | ~$3 in / ~$15 out (UNVERIFIED current) | 5 (best brevity + tone) | 3-6s | 90% read / 25% write premium (VERIFIED) | $5-10 | **Primary recommendation** |
| Claude Haiku 4.5 | ~$0.25 in / ~$1.25 out (UNVERIFIED current) | 4 | 1-2s | 90% read / 25% write (VERIFIED) | $0.40-0.80 | **Used for judging gate** |
| Claude Opus 4.x | ~$15 in / ~$75 out (UNVERIFIED current) | 5 | 6-12s | 90% read (VERIFIED) | $25-50 | Overkill for short copy |
| OpenAI GPT-4o | ~$2.50 in / ~$10 out (UNVERIFIED current) | 5 | 3-6s | Auto prefix cache (~50%, UNVERIFIED) | $4-8 | Failover model |
| OpenAI GPT-4o-mini | ~$0.15 in / ~$0.60 out (UNVERIFIED) | 3.5 | 1-2s | Auto prefix cache | $0.30-0.60 | Cheaper judge alternative |
| Gemini 2.5 Pro | $1.25 in (≤200k) / $10 out (VERIFIED ai.google.dev/pricing) | 4.5 | 4-8s | Implicit caching (UNVERIFIED) | $3-6 | Long-context flex |
| Gemini 2.5 Flash | $0.30 in / $2.50 out (VERIFIED) | 4 | 1-3s | Implicit caching | $0.50-1 | Free tier viable for testing |
| Gemini 2.5 Flash-Lite | $0.10 in / $0.40 out (VERIFIED) | 3.5 | <1s | Implicit caching | $0.10-0.30 | Cheap judge |
| Local Llama 3.3 70B (Ollama, M-series Mac) | $0/token | 3.5-4 | 2-5s on M3 Max | n/a | $0 (after $3K hardware) | Long payback |
| Local Qwen 2.5 72B Instruct | $0/token | 4 | 2-5s | n/a | $0 (hardware) | Strong open weights |
| Local Mistral Small 3 24B | $0/token | 3 | <2s | n/a | $0 | Runs on 32GB Mac |

Pricing rows marked UNVERIFIED were not directly fetched against the live vendor pricing page in this pass — `claude.com/pricing#api` returned a redirect / consumer-plan view rather than the API rate card. Treat the API numbers as widely-cited 2026 community values; before hard-coding the cost monitor, refetch from `console.anthropic.com` and `platform.openai.com/docs/pricing`.

Quality column is opinion, not benchmark; replace with your own A/B once you have ≥30 approved drafts.

## Detailed implementation

### Repo layout

```
ai-news-shorts/
├── layers/
│   └── 03-drafting.md            # this file
├── drafts/
│   └── 2026-06-06/
│       ├── draft_001.json
│       └── draft_001.md          # human-readable rendering
├── voice/
│   ├── voice.md                  # single-page brand voice doc
│   └── examples/
│       ├── example_01.json       # past approved draft
│       ├── example_02.json
│       └── ...
├── prompts/
│   ├── draft.system.md
│   ├── draft.user.tmpl
│   └── judge.system.md
└── src/
    └── drafting/
        ├── client.py
        ├── schema.py
        ├── prompt.py
        └── judge.py
```

### voice.md (template)

```markdown
# AI News Shorts — Brand Voice

## In one line
Sober, fast, opinionated AI-news shorts for builders. Less hype than @rowancheung, more useful than a TLDR clip.

## Always
- Lead with the *cadence* or *implication*, not the press-release fact.
- Use 1 number per script — pick the one that reframes the story.
- One opinion per draft. Stake it. No hedging like "this could be interesting."
- 7th-grade reading level. Short sentences. Active voice.
- Credit the source on screen ("Source: anthropic.com" / "@AnthropicAI on X").

## Never
- Marketing adjectives: revolutionary, game-changing, mind-blowing, unprecedented.
- Vague AI tropes: "the future of AI", "AI is changing everything".
- Two opinions in one script (waters them down).
- Speculative claims not in the source.
- Emojis in the voiceover script (they're for the caption only).

## Word/length budgets
- headline: 2-5 words, ALL CAPS-eligible
- commentary_line: ≤ 25 words, must contain a stance
- voiceover_script: 50-110 words for IG (~15-30s); 90-160 words for YT (~30-50s)
- caption_ig: ≤ 220 chars before hashtags
- hashtags: 10-15

## CTA library
- "Full breakdown in tomorrow's newsletter — link in bio."
- "Subscribe for the daily AI digest — link in bio."
- "Daily AI news, no fluff — newsletter link in bio."

## Hashtag bank
core: #AI #AINews #MachineLearning #LLM #GenerativeAI #TechNews
adjacent: #DeepLearning #DataScience #AIcommunity #FutureTech
format: #Shorts #Reels
```

### draft.system.md (prompt skeleton — kept stable to maximize cache hits)

```
You are the staff writer for "AI News Shorts," a daily short-form channel for
builders. You convert a single news item into a publish-ready draft package.

# Brand voice
{{insert voice.md verbatim}}

# Few-shot examples (5 approved past drafts)
{{insert examples/*.json verbatim, comma-separated array}}

# Hard rules
1. Output ONLY by calling the `emit_draft` tool. Do not write prose.
2. Every factual claim in `voiceover_script` MUST be entailed by the source text
   provided in the user message. If you cannot verify a claim from the source,
   omit it.
3. `commentary_line` MUST be your ORIGINAL framing — a stance, an implication,
   or a comparison NOT present verbatim in the source. This is a legal
   compliance requirement (YouTube Inauthentic Content policy).
4. Use ONE number per script. Pick the one that reframes the story.
5. Match the length budgets in the voice doc exactly.
6. Hashtag count must be 10-15. Pull from the bank, add 1-3 item-specific tags.
7. `music_mood` must be one of: chill, hype, serious, neutral.
8. If `category` is "model_release" or "benchmark", default music_mood to neutral.
   If "drama" or "controversy", serious. If "demo" or "product_launch", hype.
```

### draft.user.tmpl

```
# News item to draft

source_url: {{source_url}}
x_post_url: {{x_post_url}}
source_handle: {{source_handle}}
source_tier: {{source_tier}}
category: {{category}}
captured_at: {{captured_at}}

## Source text (verbatim — do not invent beyond this)
{{source_text}}

## Task
Draft the post for platforms: instagram_reels, youtube_shorts.
Call emit_draft once.
```

### Concrete code/config snippets

#### `src/drafting/schema.py`

```python
from pydantic import BaseModel, Field, conlist
from typing import Literal

MusicMood = Literal["chill", "hype", "serious", "neutral"]
Platform = Literal["instagram_reels", "youtube_shorts"]

class Draft(BaseModel):
    headline: str = Field(min_length=4, max_length=40)
    commentary_line: str = Field(min_length=20, max_length=180)
    voiceover_script: str = Field(min_length=200, max_length=1200)
    voiceover_duration_sec: int = Field(ge=15, le=60)
    on_screen_text: conlist(str, min_length=2, max_length=5)
    caption_ig: str = Field(max_length=2200)
    caption_yt: str = Field(max_length=5000)
    hashtags: conlist(str, min_length=10, max_length=15)
    cta: str
    screenshot_subject: str
    b_roll_suggestions: conlist(str, min_length=2, max_length=5)
    music_mood: MusicMood
    platform_targets: conlist(Platform, min_length=1, max_length=2)

EMIT_DRAFT_TOOL = {
    "name": "emit_draft",
    "description": "Emit the full draft package as structured JSON.",
    "input_schema": Draft.model_json_schema(),
}
```

#### `src/drafting/client.py`

```python
import os, json, time, hashlib
from pathlib import Path
from anthropic import Anthropic
from .schema import EMIT_DRAFT_TOOL, Draft

client = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

VOICE_MD = Path("voice/voice.md").read_text()
EXAMPLES = [json.loads(p.read_text()) for p in sorted(Path("voice/examples").glob("*.json"))]
SYSTEM_TMPL = Path("prompts/draft.system.md").read_text()
USER_TMPL = Path("prompts/draft.user.tmpl").read_text()

def _system_block() -> list[dict]:
    body = SYSTEM_TMPL.replace(
        "{{insert voice.md verbatim}}", VOICE_MD
    ).replace(
        "{{insert examples/*.json verbatim, comma-separated array}}",
        json.dumps(EXAMPLES, indent=2),
    )
    return [{
        "type": "text",
        "text": body,
        "cache_control": {"type": "ephemeral"},  # 5-min cache, 1024-tok min
    }]

def draft_one(item: dict) -> tuple[Draft, dict]:
    user_msg = USER_TMPL
    for k, v in item.items():
        user_msg = user_msg.replace("{{" + k + "}}", str(v))
    resp = client.messages.create(
        model="claude-sonnet-4-5",
        max_tokens=1500,
        system=_system_block(),
        tools=[EMIT_DRAFT_TOOL],
        tool_choice={"type": "tool", "name": "emit_draft"},
        messages=[{"role": "user", "content": user_msg}],
    )
    tool_use = next(b for b in resp.content if b.type == "tool_use")
    draft = Draft.model_validate(tool_use.input)
    usage = {
        "tokens_in": resp.usage.input_tokens,
        "tokens_out": resp.usage.output_tokens,
        "cache_read": getattr(resp.usage, "cache_read_input_tokens", 0),
        "cache_write": getattr(resp.usage, "cache_creation_input_tokens", 0),
    }
    return draft, usage
```

#### `src/drafting/judge.py` (Haiku-as-judge gate)

```python
from anthropic import Anthropic
import json, os

client = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

JUDGE_SCHEMA = {
    "name": "verdict",
    "description": "Pass/fail the draft against quality gates.",
    "input_schema": {
        "type": "object",
        "properties": {
            "entailment_pass": {"type": "boolean",
                "description": "True iff every factual claim in voiceover_script is supported by source_text."},
            "originality_pass": {"type": "boolean",
                "description": "True iff commentary_line contains an original stance, implication, or comparison NOT verbatim in source_text."},
            "length_pass": {"type": "boolean"},
            "brand_safety_pass": {"type": "boolean",
                "description": "True iff no profanity, slurs, or banned topics."},
            "fail_reasons": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["entailment_pass", "originality_pass", "length_pass", "brand_safety_pass", "fail_reasons"],
    },
}

JUDGE_SYSTEM = """You are a strict editor. Given a source text and a drafted
post, return a structured verdict via the `verdict` tool. Be conservative:
when in doubt, FAIL. Length budgets:
- voiceover_script: 50-160 words
- caption_ig: <= 2200 chars
- hashtags: 10-15
"""

def judge(draft: dict, source_text: str) -> dict:
    user = f"# Source\n{source_text}\n\n# Draft\n{json.dumps(draft, indent=2)}"
    resp = client.messages.create(
        model="claude-haiku-4-5",
        max_tokens=400,
        system=JUDGE_SYSTEM,
        tools=[JUDGE_SCHEMA],
        tool_choice={"type": "tool", "name": "verdict"},
        messages=[{"role": "user", "content": user}],
    )
    return next(b for b in resp.content if b.type == "tool_use").input
```

#### Pipeline glue (one item end-to-end)

```python
from src.drafting.client import draft_one
from src.drafting.judge import judge
import json, datetime, pathlib

def draft_and_gate(item: dict, max_retries: int = 1) -> dict:
    for attempt in range(max_retries + 1):
        draft, usage = draft_one(item)
        verdict = judge(draft.model_dump(), item["source_text"])
        if all(verdict[k] for k in ("entailment_pass", "originality_pass",
                                    "length_pass", "brand_safety_pass")):
            break
        if attempt == max_retries:
            return {"status": "failed", "verdict": verdict,
                    "draft": draft.model_dump(), "usage": usage}
        # feed verdict back as a self-correction nudge
        item = {**item, "source_text": item["source_text"]
                + f"\n\n# Editor feedback (fix these): {verdict['fail_reasons']}"}
    today = datetime.date.today().isoformat()
    out_dir = pathlib.Path(f"drafts/{today}")
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"{item['item_id']}.json"
    payload = {
        "draft_id": f"draft_{today}_{item['item_id']}",
        "item_id": item["item_id"],
        **draft.model_dump(),
        "model_used": "claude-sonnet-4-5",
        **usage,
        "verdict": verdict,
        "drafted_at": datetime.datetime.utcnow().isoformat(),
    }
    out_file.write_text(json.dumps(payload, indent=2))
    return {"status": "passed", **payload}
```

#### Optional Notion sync (run only when env flag set)

```python
import os, requests
NOTION_TOKEN = os.environ.get("NOTION_TOKEN")
NOTION_DB = os.environ.get("NOTION_DRAFTS_DB")

def push_to_notion(payload: dict):
    if not NOTION_TOKEN: return
    r = requests.post("https://api.notion.com/v1/pages", headers={
        "Authorization": f"Bearer {NOTION_TOKEN}",
        "Notion-Version": "2022-06-28",
        "Content-Type": "application/json",
    }, json={
        "parent": {"database_id": NOTION_DB},
        "properties": {
            "Name": {"title": [{"text": {"content": payload["headline"]}}]},
            "Status": {"select": {"name": "Drafted"}},
            "Commentary": {"rich_text": [{"text": {"content": payload["commentary_line"]}}]},
            "Caption IG": {"rich_text": [{"text": {"content": payload["caption_ig"][:2000]}}]},
            "Source URL": {"url": payload.get("source_url")},
        },
    })
    r.raise_for_status()
```

## Cost ladder (Tier 0 / Tier 1 / Tier 2)

Math assumptions: 3 posts/day = 90 posts/month. Static system block ≈ 4,000 tokens (voice.md + 5 example drafts). Per-item user message ≈ 800 tokens. Output ≈ 700 tokens. Judge call: ≈1,500 tokens in, 200 out. UNVERIFIED current API rates; recompute when launching.

### Tier 0 — Free / cost-zero (validation phase)

- **Drafting model:** Gemini 2.5 Flash via `aistudio.google.com` free tier (1,500 RPD, prompts may be used to improve products — VERIFIED).
- **Judge model:** Same model, second prompt.
- **Storage:** Local git repo only. No Notion.
- **Voice corpus:** voice.md + 3 hand-written examples.
- **Hardware:** Existing laptop.
- **Monthly cost:** **$0**.
- **Limits:** No prompt caching benefit at the free tier; quality on tone-sensitive copy is meaningfully below Sonnet (UNVERIFIED).
- **Use when:** First 30 days, validating format/voice before spending.

### Tier 1 — Recommended primary (~$5–10/mo)

- **Drafting model:** Claude Sonnet 4.5 with prompt caching on system block.
- **Judge model:** Claude Haiku 4.5.
- **Storage:** Git repo (canonical) + optional Notion mirror.
- **Voice corpus:** voice.md + 5–10 examples (rotated as new approved drafts land).
- **Cost math (UNVERIFIED rates):**
  - Static block 4K tokens × $3/1M = $0.012 base input. Cache write 1.25× = $0.015 once per 5min window. Cache read 0.10× = $0.0012 per item after first.
  - Assume cache hits 80% of calls (3 posts within a 5-min window during your daily authoring session) → effective avg input cost per call: ~$0.0035.
  - User message 0.8K × $3/1M = $0.0024 (not cached).
  - Output 700 × $15/1M = $0.0105.
  - Judge: 1.5K × $0.25/1M + 200 × $1.25/1M = $0.0006.
  - **Per draft ≈ $0.017. 90/mo ≈ $1.50/mo on Anthropic.**
- **Add:** ~$3-5/mo of headroom for failed-gate retries and ad-hoc reruns.
- **Realistic monthly:** **$5–10/mo**.
- **Use when:** Days 30–180, you want quality without paying for Opus.

### Tier 2 — Quality-maximizing (~$25–40/mo)

- **Drafting model:** Sonnet 4.5 + Opus 4.x for top-of-funnel "hero" posts (~3/week) where you want a longer take.
- **Judge model:** Sonnet 4.5 (stricter than Haiku, catches edge cases).
- **Voice corpus:** Lightweight RAG over `drafts/**/*.json` past-approved corpus using `sqlite-vec` or `lancedb` (free, local). Top-k=5 examples retrieved per draft instead of fixed.
- **Storage:** Git + Notion + Airtable (Airtable for grid view of last 30 days; free tier ≤1000 rows is fine).
- **Cost math:**
  - Sonnet drafting: ~$1.50/mo as Tier 1.
  - Opus hero posts: 12/mo × $0.30 each ≈ $4/mo.
  - Sonnet judging: 90 × $0.005 ≈ $0.50/mo.
  - Buffer: $20-30/mo for re-runs, A/B tests, regenerations.
- **Realistic monthly:** **$25–40/mo**.
- **Use when:** 10K+ followers and a sponsorship pipeline; brand-voice deviations cost money.

## Decision matrix

| If your situation is… | Pick this stack | Why |
|---|---|---|
| Solo, days 1-30, validating format | Tier 0 (Gemini Flash free) | $0; quality good enough to test if voice resonates |
| Solo, days 30-180, posting daily | **Tier 1 Sonnet 4.5 + Haiku judge + git** | Best quality-per-dollar, full control, $5-10/mo |
| Followers >5K, sponsorship inbound | Tier 2 Sonnet+Opus hybrid | Voice quality is now revenue-correlated |
| You own a 64GB+ M-series Mac and >20 posts/day | Local Llama/Qwen + Sonnet for hero posts | Hardware amortizes at high volume |
| You already pay for ChatGPT Plus/Pro | GPT-4o + Structured Outputs | Saves a vendor account; quality parity (UNVERIFIED) |
| You want zero LLM dependency | Manual drafting in Notion | Costs your time; not recommended past 1 post/week |

## Failure modes and mitigations

1. **Style drift** — after 60 days, drafts start sounding like generic LLM output (longer sentences, more hedging, return of banned adjectives).
   - **Detection:** Weekly diff against `voice/examples/` — Haiku-as-judge runs a "voice match: 1-5" scoring pass on the last 7 drafts; if rolling avg drops below 4, alert.
   - **Mitigation:** Refresh few-shot examples monthly. Add 1-2 explicit "before/after" pairs to voice.md showing what NOT to write.

2. **Hallucination** — voiceover_script contains a claim not in `source_text` (a benchmark number, a date, a named person).
   - **Detection:** LLM-judge `entailment_pass` flag. Backstop with a regex pass for numbers/dates against the source text.
   - **Mitigation:** First-attempt failure → retry once with the failed claims listed in the prompt. Second failure → kick to manual review queue.

3. **Length overshoot/undershoot** — voiceover_script too long for IG (>30s when read aloud) or too short for YT.
   - **Detection:** Word count × ~150wpm = duration estimate; gate enforces budgets in voice.md.
   - **Mitigation:** Hard length constraint in tool schema (`max_length` on the field). Retry with explicit "trim to N words" instruction.

4. **Tone mismatch** — model produces hype on a "drama" item or vice versa.
   - **Detection:** `music_mood` choice diverges from category default rule in system prompt; judge flags it.
   - **Mitigation:** Explicit category→mood mapping table in system prompt (already in draft.system.md §8).

5. **Originality failure (compliance gate breach)** — `commentary_line` is a paraphrase of source headline, not an original stance.
   - **Detection:** `originality_pass=false` from judge. Sentence-similarity backstop: cosine sim between commentary_line and source first sentence >0.85 → fail.
   - **Mitigation:** This is the legally-load-bearing gate. Any failure here MUST go to manual review — never auto-publish. Track originality-fail rate; if >10% of drafts fail, the system prompt needs harder examples of stance vs. paraphrase.

6. **Banned-tag bleed** — model picks a hashtag that's been shadow-banned or banned by IG.
   - **Detection:** Static denylist (`hashtags/banned.txt`) checked post-emit.
   - **Mitigation:** Keep denylist updated quarterly from public sources. Strip on detection, fill from hashtag bank.

7. **Caption length overflow on IG** — total caption + hashtags exceeds 2200 chars.
   - **Detection:** Pydantic schema validation post-emit.
   - **Mitigation:** Truncate at last sentence boundary before hashtag block; warn in log.

8. **Source text was already AI-generated marketing** (e.g., a vendor blog post) — model parrots marketing voice.
   - **Detection:** Hard to detect mechanically; manual spot check.
   - **Mitigation:** Add explicit anti-marketing rule in voice.md ("Never use the source's adjectives — use your own neutral descriptors"). Pre-clean source_text by stripping the first paragraph (often pure marketing) before passing in.

9. **Cache invalidation cost spike** — every edit to voice.md or examples invalidates the 5-min cache; if you edit during an authoring session, all 90 prompts that day pay full input price.
   - **Detection:** Track `cache_creation_input_tokens` per call.
   - **Mitigation:** Edit voice.md only at the start of a session; rerun pending drafts in one batch after edits.

10. **Vendor outage / model deprecation** — Anthropic API down, or model name changes.
    - **Detection:** API error rate >5% in a 10-min window.
    - **Mitigation:** GPT-4o failover behind an `LLM_PROVIDER` env var; identical schema, identical voice doc, output is interchangeable.

## Open questions

1. **Does Anthropic's prompt caching actually achieve the assumed 80% hit rate in a "burst-then-idle" authoring pattern?** The 5-min default TTL means a session pause >5 min loses the cache. Tier 1 cost math is sensitive to this; instrument `cache_read_input_tokens` from day 1 and recompute after 30 days. Consider 1-hour TTL (2× write cost) if hit rate <50%.

2. **What's the actual quality delta between Sonnet 4.5 and GPT-4o on this exact task in 2026?** The recommendation rests on community-eval intuitions, not a head-to-head. Run a 20-item A/B with blind voice-match scoring after week 1. If GPT-4o ties or wins on >12/20, switch primary (cheaper).

3. **Is RAG over `drafts/**/*.json` worth it before crossing 50 approved drafts?** Static 5-shot probably wins on coherence below that volume; RAG starts paying off when the corpus has enough diversity to retrieve relevant exemplars per category.

4. **What does "meaningful difference" actually clear YPP review in 2026?** Anchor open-question #1. The `commentary_line` + voiceover narration + on-screen original framing combo is our hypothesis; need a real submission to verify. Mitigation: keep first 30 videos manually reviewed by you before publish; once 5 pass YPP review, codify the pattern.

5. **Should the layer emit two voiceover_script variants (IG-short vs YT-long) per draft, or one and let the Render layer trim?** Current contract has one; Render layer has to choose. Two-variant adds tokens but eliminates render-layer trimming logic. Decide after first 30 renders show whether trim quality is acceptable.

6. **Banned-hashtag list — where is the canonical 2026 source?** No public official IG list exists; community-maintained lists (e.g. `banned-hashtags-list` GH repos) are noisy. Likely best path: monitor reach metrics per hashtag and auto-add ones with consistently <10% reach to a local denylist.

7. **Should the LLM-judge run on *every* draft or only sampled?** Per-draft cost is negligible (~$0.0006), so default is every-draft. But if Anthropic raises Haiku prices, a 1-in-3 sample with daily aggregate review may be enough.

8. **Does Notion-as-mirror add real value over `git log`?** Notion gives a non-CLI grid view, useful if you sometimes draft from phone/iPad. If you only ever review on laptop, skip it — git is sufficient.

9. **Voice.md plus 5 examples ≈ 4K tokens — is that the right size?** Below 1,024 tokens → no caching (Sonnet min). Above ~10K → diminishing returns. The sweet spot is probably 3-6K; tune after 60 days based on style-match scores.

10. **What happens when source_text is non-English (e.g. a Chinese lab announcement) and we want English output?** Current system prompt assumes English source. Add an explicit translate-then-draft step, or accept that drafts on non-English sources go to manual review. Open per category.

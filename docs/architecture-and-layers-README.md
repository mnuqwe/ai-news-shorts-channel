# AI News Shorts — Project Hub

> A solo, cost-optimized, manual-posting pipeline that turns AI-news source posts (X, arXiv, Reddit, HF, newsletters) into IG Reels + YT Shorts that satisfy YouTube's Inauthentic Content policy.
>
> Anchor research: `/Users/mnuqwe/Desktop/workspace-hub/personal/ai-news-short-form-automation-2026-06-06.md`
> Last updated: 2026-06-06.

---

## 1. Project status

> 📌 **The build diverged from the design below. For what actually runs, read [`architecture/AS-BUILT.md`](architecture/AS-BUILT.md)** — the authoritative as-built architecture (local Textual Autopilot TUI over HyperFrames + Kokoro, scraping Reddit with Playwright, $0/mo). The layer specs and `architecture/architecture.md` in this folder are the **original 2026-06-06 design** (VPS + Notion + n8n + RSSHub + Remotion + ElevenLabs) and now carry banners pointing to the live code. Keep them for design rationale; trust `AS-BUILT.md` for the system.

**Current phase: SHIPPING (live pipeline).** The primary live path is the **Autopilot TUI** (`scripts/autopilot.py`); the original 6-layer batch pipeline is **legacy / one-shot**. Manual posting + analytics feedback (Layer 6) remains deferred design-only work.

### Live vs legacy / design-only — at a glance

| Status | What |
|---|---|
| ✅ **live (primary)** | Autopilot TUI (`scripts/autopilot.py` → `scripts/tui/` → `scripts/pipeline/engine.py`); standalone media CLIs (`scripts/make_*.py`); the live LLM layer (`relevance.py`/`ranking.py`/`grouping.py`, gated by `channel.yaml`); the HyperFrames render core (`render_helpers.py`) |
| ⚠️ **partial** | `scripts/render_post.py` (`script.json → final.mp4` works, but its `posts/` inputs come only from the doc-only `/draft-top-3`) |
| 🗄️ **legacy / one-shot** | `scripts/ingest.py` + `scripts/prefilter.py` (ran once 2026-06-06); the `docs/claude-commands/*.md` slash-command docs (not installed) |
| ❌ **never built** | Notion, Telegram, Cloudflare R2, n8n, MiniLM, ElevenLabs, Remotion, `feedback_loop.py`, the Hetzner VPS (RSSHub+Redis in `infra/` run only to back the legacy ingester) |

| Stage | Marker |
|---|---|
| Idea | ✓ done |
| Research | ✓ done — anchor report + 6 layer specs + 3 operations docs |
| Planning | ✓ done — architecture + execution plan complete |
| Building | ✓ done — live pipeline built (Autopilot TUI, HyperFrames render, 8 templates, niche-relevance judge) |
| **Shipping** | **← we are here** — TUI in use; manual posting; analytics feedback loop deferred |

What's built (see the repo root [`README.md`](../README.md) for the live code map):

- **Layer 1 — Ingestion:** `scripts/ingest.py` pulls + normalizes ~30 sources into `data/raw/<date>.jsonl`.
- **Layer 2 — Filter & Rank:** `scripts/prefilter.py` + the `/rank-today` slash command → `data/ranked/<date>.json`.
- **Layer 3 — Drafting:** `/draft-top-3` applies `voice/voice.md` + a 5-check judge gate → `posts/<date>/<slug>/script.json`.
- **Layer 4+5 — Assembly & Audio:** **HyperFrames** (HTML + GSAP) + Kokoro TTS + faster-whisper captions + ffmpeg loudnorm/sidechain. `scripts/render_post.py` drives the script.json → MP4 path; standalone `make_video.py` / `make_simple_video.py` / `make_carousel.py` CLIs render 8 templates from a single YAML.

> **Note:** the asset-assembly stack settled on **HyperFrames**, not Remotion (which the layer-04 spec and tool-decision-matrix originally recommended). HyperFrames keeps the composition as a plain HTML file with a GSAP timeline and renders it through headless Chrome — see [`renderer/templates/TEMPLATES.md`](../renderer/templates/TEMPLATES.md) and [`_research/heygen-hyperframes-vs-remotion-2026.md`](_research/heygen-hyperframes-vs-remotion-2026.md). The layer-04 doc below is preserved as the original design rationale.

The full research, architecture, and 90-day execution plan below remain the design corpus that informed the build.

---

## 2. Quick links

### Research
- [Anchor research report (2026-06-06)](../ai-news-short-form-automation-2026-06-06.md) — 22 adversarially-verified claims, primary-source citations.
- [`_research/00-anchor-digest.md`](_research/00-anchor-digest.md) — ground-truth digest of the anchor report; the "what's verified vs. UNVERIFIED" map for downstream agents.

### Architecture
- ⭐ [`architecture/AS-BUILT.md`](architecture/AS-BUILT.md) — **authoritative as-built architecture.** The live Autopilot TUI pipeline, the engine core, the live LLM layer, the HyperFrames render core + template contract, the two output families, on-disk layout, and an explicit live-vs-legacy map. **Start here.**
- [`architecture/architecture.md`](architecture/architecture.md) — **original 2026-06-06 design (superseded).** TL;DR, big ASCII diagram of all 6 layers, stack archetypes (Frugal / Solid / Polished), 10 ADRs, explicit non-goals. Read for design rationale; the system diverged — see `AS-BUILT.md`.

### Layer specs (one file per layer)
- [`layers/01-ingestion.md`](layers/01-ingestion.md) — Pull 30+ source feeds into one normalized stream. RSSHub + native RSS + Notion DB.
- [`layers/02-filter-rank.md`](layers/02-filter-rank.md) — Reduce 200–1000 items/day to 1–3 publish candidates. Hard SQL filter → MiniLM dedup → Claude Haiku rank → Notion approval gate.
- [`layers/03-drafting.md`](layers/03-drafting.md) — Sonnet 4.5 + Haiku judge with prompt caching. Brand voice doc + few-shot examples. Mandatory original commentary.
- [`layers/04-asset-assembly.md`](layers/04-asset-assembly.md) — Remotion + ElevenLabs + faster-whisper + Playwright + ffmpeg. Composition with hook → screenshot → commentary card → CTA.
- [`layers/05-music-audio.md`](layers/05-music-audio.md) — Pixabay Music with `license.json` audit trail. ffmpeg loudnorm + sidechaincompress to -14 LUFS.
- [`layers/06-manual-posting-feedback.md`](layers/06-manual-posting-feedback.md) — Notion queue DB + Telegram digest + manual phone post + weekly analytics feedback loop.

### Operations
- [`operations/build-plan-by-layer.md`](operations/build-plan-by-layer.md) — **The actual to-do list**: layer-by-layer task plan in build order, with manual-first stages and explicit "defer-if" gates. **Start here when you're ready to build.** Phase 0 = first post in 2 hours, all manual. Phase 1 = 5 posts + voice doc + first slash command. Phase 2 = Remotion + Kokoro. Phase 3 = full ranker + drafter via Claude Code. Phase 4 = RSSHub on VPS (last). 30 hrs of focused work over 6 weeks.
- [`operations/claude-code-as-llm.md`](operations/claude-code-as-llm.md) — **Cost-killer pattern**: use the existing Claude Code subscription to power Filter/Rank + Drafting at $0 marginal LLM cost (instead of $7–12/mo of API). Slash-command operator ritual, fallback plan, supersedes the API line items in cost-optimization.md and tool-decision-matrix.md for the personal-project tier.
- [`operations/cost-optimization.md`](operations/cost-optimization.md) — Master cost matrix per layer × tier; cost-killer recommendations; one-time vs recurring; scaling cost projection at 1 / 5 / 10 posts/day. **Note:** the LLM line items are revised down by ~$10/mo when claude-code-as-llm.md is applied.
- [`operations/tool-decision-matrix.md`](operations/tool-decision-matrix.md) — Master tool table with cost, OSS status, lock-in risk, MCP/API stability per tool. Three pre-built archetype stacks. The single specific recommendation. **Note:** Anthropic API rows are demoted from primary to fallback in the Claude-Code-as-LLM pattern.
- [`operations/legal-policy-hardening.md`](operations/legal-policy-hardening.md) — YT Inauthentic Content compliance playbook, X screenshot strategy, music licensing matrix, DMCA response plan, account-safety patterns, disclosure best practices, risk register.
- [`operations/execution-plan.md`](operations/execution-plan.md) — 90-day phased roadmap with decision gates, weekly KPI dashboard, time-investment estimates.

---

## 3. Project goals

1. **Build a daily AI-news short-form channel (IG Reels + YT Shorts) that runs on ≤10 minutes/day of operator time** once the pipeline is wired. Asset production (ingest → rank → draft → render → queue) is fully automated; only approval and posting are human.
2. **Stay YPP-eligible from day one** by injecting "meaningful original commentary" into every Short — voiceover ≥10 s + on-screen "Why this matters" card with ≥3 original bullets — per the YouTube Inauthentic Content policy effective 2025-07-15 (anchor claims #8–#11).
3. **Use the videos as the audience-building front door for a Beehiiv newsletter**, which is the actual monetization vehicle (per the Rundown AI playbook in anchor §6.1: ads + paid education + job board + sponsored content). YT Shorts RPM is rounding error compared to a single $2K newsletter sponsorship at 10K subs.

---

## 4. Constraints

1. **Solo operator, manual posting.** No team, no scheduler, no auto-posting in v1. The pipeline ends at "publish-ready MP4 + caption draft in a Notion queue." This saves $10–39/mo and avoids the IG `instagram_business_content_publish` app-review and YT Data API audit gates.
2. **Cost-optimized.** Prefer self-hostable / OSS / free / one-time-cost tools over recurring SaaS. Recommended baseline **~$5–7/mo all-in when leveraging (a) the existing Claude Code subscription for ranking/drafting and (b) Kokoro-82M for TTS** (Apache 2.0, local, free — replaces ElevenLabs Starter as primary). See [`operations/claude-code-as-llm.md`](operations/claude-code-as-llm.md) and [`layers/04-asset-assembly.md`](layers/04-asset-assembly.md) §TTS. Frugal Tier 0 stack runs at ~$5/mo (just the VPS). Recurring SaaS is rejected unless it solves a specific pain free tools can't — voice cloning of your own voice is the one place where ElevenLabs Pro ($22/mo) becomes the upgrade path.
3. **Policy-compliant by construction, not by hope.** Architecture choices that conflict with YT Inauthentic Content policy (Submagic-style template SaaS, multi-tweet compilations, screenshot-without-commentary) are rejected at the architecture layer, not patched later. See ADRs 004 and 007 in `architecture/architecture.md`, plus the per-post compliance checklist in `operations/legal-policy-hardening.md` §2.

---

## 5. Where to start reading

Recommended reading order for someone (or future-you) opening this folder fresh:

1. **`architecture/architecture.md` §1 (TL;DR) and §2 (diagram).** ~5 minutes. Get the 30,000-foot view of the system, the 6 layers, the constraints.
2. **`_research/00-anchor-digest.md`.** ~10 minutes. Ground-truth the verified claims (especially the YT Inauthentic Content rules, IG Graph API limits, YT API audit gotcha) before reading anything that depends on them.
3. **`operations/tool-decision-matrix.md` §5 (My Final Recommendation).** ~5 minutes. The single specific stack: every tool, every cost, every "why this exact pick."
4. **`operations/cost-optimization.md` §1 (master matrix) + §8 (recommended starting budget month 1/3/6).** ~8 minutes. Make the cost picture concrete.
5. **`operations/legal-policy-hardening.md` §1 (per-platform policy table) + §3 (original-commentary deep-dive).** ~10 minutes. Internalize the binding constraint before designing anything else.
6. **`operations/execution-plan.md`.** ~10 minutes. Phase 0 → Phase 4 with decision gates and the weekly KPI dashboard. The actual "what to do next" doc.
7. **Layer files in pipeline order: 01 → 02 → 03 → 04 → 05 → 06.** Read them when you're about to implement a specific layer, not before. Each is 2–4K words; skim sections "Recommended primary stack" and "Concrete code/config snippets" to get unstuck on a specific build step.

If you only have 15 minutes total: read steps 1, 3, and 6 above.

**If you're ready to BUILD now:** open [`operations/build-plan-by-layer.md`](operations/build-plan-by-layer.md) and start with **Phase 0** — first post in 2 hours, no code, no infra. The 6 layer docs are reference material for when each phase task asks for them.

---

## 6. Project tree

```
personal/ai-news-shorts/
├── README.md                          ← you are here
├── architecture/
│   └── architecture.md                # TL;DR + diagram + ADRs + non-goals
├── _research/
│   └── 00-anchor-digest.md            # ground-truth digest of anchor report
├── layers/
│   ├── 01-ingestion.md                # RSSHub, native RSS, Notion sink
│   ├── 02-filter-rank.md              # SQL filter → MiniLM dedup → Haiku rank → Notion gate
│   ├── 03-drafting.md                 # Sonnet 4.5 + Haiku judge, voice.md + few-shots
│   ├── 04-asset-assembly.md           # Remotion + ElevenLabs + faster-whisper + Playwright + ffmpeg
│   ├── 05-music-audio.md              # Pixabay + freesound + ffmpeg loudnorm/sidechaincompress
│   └── 06-manual-posting-feedback.md  # Notion queue + Telegram + R2 + analytics feedback loop
└── operations/
    ├── cost-optimization.md           # master cost matrix + cost-killer table + 6-month budget
    ├── tool-decision-matrix.md        # master tool table + 3 stack archetypes + final pick
    ├── legal-policy-hardening.md      # YT/IG/X compliance + DMCA + risk register
    └── execution-plan.md              # 90-day phased roadmap + KPI dashboard + decision gates
```

The anchor research file is one level up at `personal/ai-news-short-form-automation-2026-06-06.md`. Once the project starts shipping, expect new top-level dirs: `src/` (drafting + ingestion + audio code), `infra/` (docker-compose + cron + nginx), `voice/` (voice.md + examples), `assets/` (music + sfx libraries), `drafts/YYYY-MM-DD/` (canonical drafts), `queue/YYYY-MM-DD/` (rendered MP4s ready for posting), `archive/YYYY-MM-DD/` (forensic mirror), `legal/takedowns/` (DMCA archive when applicable).

---

## 7. Status / TODO

### Documented (planning corpus complete)

- [x] Anchor research with adversarial verification (22 claims, 3-vote pass)
- [x] Anchor digest summarizing verified-vs-UNVERIFIED truth
- [x] Architecture overview with ASCII diagram + 10 ADRs + explicit non-goals
- [x] Layer 01 — Ingestion (sources catalog, schema, scheduler, failure modes)
- [x] Layer 02 — Filter & Rank (4-stage pipeline with prompts and SQL)
- [x] Layer 03 — Drafting (voice.md template, prompts, JSON tool schema, judge gate)
- [x] Layer 04 — Asset Assembly (Remotion composition, pipeline.py orchestrator, FFmpeg snippets)
- [x] Layer 05 — Music & Audio (license manifest, mixing pipeline, mood→track selection)
- [x] Layer 06 — Manual Posting & Feedback (Notion schema, Telegram bot, weekly cron, feedback_loop.py)
- [x] Cost optimization synthesis (master matrix + 6-month budget + scaling projection)
- [x] Tool decision matrix (master table + 3 stacks + final pick)
- [x] Legal & policy hardening playbook (per-post checklist + risk register + DMCA response)
- [x] Execution plan (90-day phased roadmap + KPI dashboard + decision gates)

### Built (none yet)

- [ ] Hetzner CPX11 VPS provisioned + Debian 12 + Docker
- [ ] RSSHub + Redis Docker Compose running with TWITTER_AUTH_TOKEN
- [ ] `sources.yaml` populated and `ai-news-ingest` Python script writing to Notion
- [ ] Notion items / approval / queue / analytics DBs created with documented schemas
- [ ] n8n self-hosted with the 4-stage filter/rank flow
- [ ] `voice.md` written + 5 hand-curated few-shot example drafts
- [ ] Drafting client (`src/drafting/client.py`) + Haiku judge
- [ ] Remotion composition (`AINewsReel.tsx`) rendered against a known-good props.json in CI
- [ ] `pipeline.py` end-to-end orchestrator (TTS → captions → screenshot → render → loudnorm)
- [ ] `assets/music/` curated with ~30 Pixabay tracks + `license.json`
- [ ] `select_music.py` + ffmpeg mix script working
- [ ] Cloudflare R2 bucket + Notion external-URL upload glue
- [ ] Telegram digest bot + 7:30am cron
- [ ] Weekly analytics CSV → Notion ingest (T0 manual; T1 API)
- [ ] `feedback_loop.py` weekly cron writing few_shot_top.json + topic_downweights.json
- [ ] dub.co or self-hosted Yourls bio link + GA4 attribution

### Launched (none yet)

- [ ] First 5 hand-crafted posts to validate the format
- [ ] Brand IG Business account + YT channel with consistent identity
- [ ] First 30 daily posts at 1/day cadence
- [ ] Ramp to 3 posts/day with stable pipeline
- [ ] First 1K followers on either platform
- [ ] First newsletter signups attributed via UTM
- [ ] First sponsorship inbound

The transition from "documented" to "built" is governed by `operations/execution-plan.md` Phase 1. The transition from "built" to "launched" by Phase 3.

---

*This README is the front door. Re-verify all UNVERIFIED pricing and policy claims at vendor pricing pages every 90 days per `operations/legal-policy-hardening.md` §10. The single most-load-bearing assertion in the entire corpus — that pure tweet-screenshot+music is YPP-ineligible — is verified against `support.google.com/youtube/answer/1311392`. Plan around it.*

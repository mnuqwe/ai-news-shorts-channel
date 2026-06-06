# Execution Plan — AI News Shorts (90-day roadmap)

> Project: ai-news-shorts | Document: operations/execution-plan.md | Last updated: 2026-06-06
> Owner: solo operator. All "owners" below are you.
> Reads from: `architecture/architecture.md`, all 6 layer docs, `operations/cost-optimization.md`, `operations/tool-decision-matrix.md`, `operations/legal-policy-hardening.md`, [`operations/claude-code-as-llm.md`](claude-code-as-llm.md).

This document is the "what to actually do, when" companion to the architecture and tool docs. It assumes the **Solid Solo (~$5–12/mo)** stack from `tool-decision-matrix.md` §5 with the **Claude Code as LLM** pattern applied (LLM cost $0 vs $7–12/mo of API), manual posting throughout the first 90 days, and 1–3 posts/day target output.

> **Phase 1 amendment — Claude Code as LLM:** Step "Set up Anthropic API key + billing alert" is **deferred** to a fallback. Replace with: (a) Author 4 slash commands in `~/.claude/commands/` — `/rank-today`, `/draft-top-3`, `/assemble-queue`, `/post-checklist`. (b) Add a `CLAUDE.md` in the project root pointing to `voice.md` and `drafts/_examples/`. See [`claude-code-as-llm.md`](claude-code-as-llm.md) for templates. Keep `ANTHROPIC_API_KEY` env var set for the fallback path; flip `LLM_MODE=api` only on vacation weeks.

The structure is: **Pre-launch (week 0) → Phase 1 Foundation (weeks 1–2) → Phase 2 Pipeline build (weeks 3–6) → Phase 3 Public launch (weeks 7–8) → Phase 4 Optimize (weeks 9–12)**, plus decision gates, weekly KPIs, and time estimates.

---

## 1. Pre-launch (week 0) — decisions and accounts before any code lands

These are the "no code yet" prerequisites. Doing them in week 0 prevents week 2 from stalling on a forgotten OAuth scope or a missing brand asset.

### 1.1 Decisions to make

Lock in writing (commit to a `decisions.md` in the repo root) before building anything:

| Decision | Pick from | Default recommendation |
|---|---|---|
| Channel handle (same on IG + YT + X for cross-platform consistency) | Pick a 12-char-or-fewer brand-able handle (no underscores if possible). Check availability across IG, YT, X, beehiiv.com subdomain, and the matching `.com` / `.so` / `.ai` domain. | "@ainewsshorts" or similar — pick something specific enough to own ("AI News Shorts" beats "Daily AI"). |
| Brand voice positioning (one sentence) | Write the in-one-line opener for `voice.md` | "Sober, fast, opinionated AI-news shorts for builders. Less hype than @rowancheung, more useful than a TLDR clip." (anchor `voice.md` template) |
| LLM provider (drafter + ranker + judge) | Anthropic / OpenAI / Gemini / Local | Anthropic (Sonnet 4.5 + Haiku) per ADR-003 |
| TTS voice | Aria / Rachel / Bella / Adam (ElevenLabs) | Pick one; do not change for first 60 days (voice consistency = brand recognition) |
| Music library start | Pixabay / Uppbeat free / YT Audio Library | Pixabay per ADR-005 |
| Queue tool | Notion / Airtable / GitHub Issues | Notion per ADR-006 |
| Newsletter platform | Beehiiv / Substack / Kit | Beehiiv (anchor §6.1 names it; free up to 2,500 subs) |
| Posting frequency target | 1/day, 2/day, 3/day | Start 1/day for first 14 published posts, then ramp to 3/day |
| Posting time-of-day | UTC vs. operator-local | Operator-local 8 a.m.; matches Telegram digest cadence |

### 1.2 Accounts to create / convert (in this order)

1. **Domain** — Cloudflare or Namecheap. ~$10/yr. Will be the bio-link / newsletter UTM destination. Park it; don't build the landing page yet.
2. **Cloudflare account** — for Cloudflare R2 free tier (10 GB, $0 egress) used for video hosting.
3. **Hetzner Cloud account** — for the CPX11 VPS. Pre-load €10 credit so provisioning is one-click in week 1.
4. **Brand IG account** — convert to **Business** (not Creator) immediately. Enable 2FA. Set bio + profile photo. Don't post yet.
5. **Brand YouTube channel** — create alongside a brand-only Google account (not your personal account). Enable 2FA. **Apply for the YouTube Data API audit on day 1** even though you are not auto-uploading in v1 — anchor claim #17 says new projects upload only-private until audited; getting it out of the way means future automation (Phase 5+) doesn't stall behind a 1–4 week audit.
6. **Brand X account** (optional but recommended for cross-distribution and for the burner account that supplies `TWITTER_AUTH_TOKEN` for RSSHub).
7. **Anthropic API key** — fund $20 to start. Set a daily $0.50 alert.
8. **ElevenLabs Starter** — $5/mo, ~30K chars. Pick the voice locked in §1.1.
9. **Notion** — free Personal plan. Create the `ai-news-shorts-queue` database with the schema in `06-manual-posting-feedback.md` Step 1.
10. **Telegram** — create a bot via `@BotFather`, copy the token. The bot only DMs you; no group setup needed.
11. **Beehiiv** — create newsletter, name it, leave the first issue unscheduled. The bio-link CTA points here from day 1.
12. **GitHub** — create a private repo `ai-news-shorts` for the voice doc, drafts, music license manifest, Remotion composition, ingestion script. Public repo for the daily drafts archive once the format is stable.
13. **Pixabay + Pexels accounts** — free accounts; API keys for the B-roll API path even if you defer using B-roll.
14. **Backblaze B2** — free 10 GB account for off-host VPS backup via `restic`.

### 1.3 Voice doc to write

Before any drafting code runs, write a 1-page `voice/voice.md` using the template in `03-drafting.md`. **Do not skip this.** The drafter's quality is bounded by this file. Required sections:

- **In one line.** Brand positioning. (See §1.1.)
- **Always.** 5–8 bullet rules (lead with cadence/implication, one number per script, one opinion per draft, 7th-grade reading level, credit source on screen).
- **Never.** Banned adjectives ("revolutionary," "game-changing"), banned tropes, two opinions per script, speculation outside source.
- **Word/length budgets.** Headline 2–5 words; commentary_line ≤25 words with a stance; voiceover_script 50–110 words for IG / 90–160 for YT; caption_ig ≤220 chars before hashtags; hashtags 10–15.
- **CTA library.** 3 variants pointing to the newsletter.
- **Hashtag bank.** Core, adjacent, format. ~30 tags total.

**Acceptance criteria:** voice doc ≤1,000 words; 5 hand-written example drafts in `voice/examples/` matching the schema in `03-drafting.md`. The drafting LLM has nothing to mimic without these.

### 1.4 Time budget for week 0

| Task | Time |
|---|---|
| Decisions doc | 1 hour |
| Account creation (all 14) | 2 hours |
| YT API audit application | 30 min (audit takes 1–4 weeks calendar time, runs in background) |
| voice.md draft | 2 hours |
| 5 example drafts (hand-written) | 3 hours |
| **Total week 0** | **~8.5 hours** |

This is the only week where you do no implementation. It is also the highest-leverage week — the voice doc and example drafts are reused on every subsequent drafting call for the channel's life.

---

## 2. Phase 1 — Foundation (weeks 1–2)

**Goal:** infrastructure online, ingestion + filter pipeline working end-to-end, **5 hand-crafted posts shipped manually** to validate the format before automation.

### 2.1 Tasks (week 1)

| # | Task | Owner | Acceptance criteria | Time |
|---|---|---|---|---|
| 1.1 | Provision Hetzner CPX11 VPS, Debian 12, SSH hardening | you | `ssh ai-news@vps` works; `ufw` allows 22/80/443 only; `unattended-upgrades` enabled | 1 h |
| 1.2 | Install Docker + Docker Compose + Caddy reverse proxy | you | `docker version` ≥ 24; Caddy serves a placeholder `index.html` over HTTPS at `vps.<your-domain>` | 1 h |
| 1.3 | Deploy RSSHub + Redis via the official compose | you | `curl -s http://localhost:1200/github/trending/daily/javascript` returns Atom XML | 1 h |
| 1.4 | Configure `TWITTER_AUTH_TOKEN` from a burner X account; verify a Twitter route works | you | `curl -s http://localhost:1200/twitter/user/sama` returns Atom XML with recent items | 1.5 h (X cookie discovery is the slow part) |
| 1.5 | Create the Notion `ai-news-shorts-queue` DB and `Items` DB with schemas from `06-…md` and `01-…md` | you | DBs exist; integration token has access; you can manually insert a row via `curl` | 1 h |
| 1.6 | Write `sources.yaml` with the hot/warm/cold tier from `01-ingestion.md` §sources catalog | you | YAML parses; URLs are reachable (each gets a one-time `curl` smoke test marked verified or UNVERIFIED) | 1.5 h |
| 1.7 | Implement `ai_news_ingest.py` (the ~120-line script in `01-ingestion.md`) | you | `./ai-news-ingest --tier=hot` ingests ≥10 items, dedups idempotently on a second run, writes to Notion + JSON-Lines | 3 h |
| 1.8 | Add cron entries (`*/30 hot`, `0 */2 warm`, `30 3 cold`) | you | `journalctl -u cron` shows successful executions for 24 h | 30 min |
| 1.9 | Set up `restic` nightly backup to Backblaze B2 | you | First backup completes < 100 MB; restore-test succeeds on a separate dir | 1 h |
| **Total week 1** | | | | **~11.5 hours** |

### 2.2 Tasks (week 2)

| # | Task | Owner | Acceptance criteria | Time |
|---|---|---|---|---|
| 2.1 | Install n8n self-hosted on the same VPS (Docker behind Caddy auth) | you | n8n UI accessible at `n8n.<vps-domain>` with basic auth; can manually create a flow | 1 h |
| 2.2 | Build n8n flow for filter/rank: SQL hard filter → MiniLM dedup (Code node, Python) → Claude Haiku batch → Notion approval write | you | Flow runs end-to-end on a test fixture of 20 items; produces 5 ranked rows in approval DB | 4 h |
| 2.3 | Stage 1 hard-filter SQL (allowlist + freshness + engagement floors + keyword gate) per `02-filter-rank.md` | you | Query returns ≥30 items/day from Notion `Items` DB after 24 h of ingestion | 1 h |
| 2.4 | Stage 2 dedup: install `sentence-transformers`, run MiniLM on a Python venv on the VPS, write `embedding_index` SQLite table | you | `is_duplicate()` correctly flags two paraphrased tweets as `near_duplicate ≥ 0.75` | 2 h |
| 2.5 | Stage 3 LLM rank: implement the batch-of-20 prompt + JSON tool-use call to Anthropic | you | A batch of 20 items returns valid JSON with `score`, `originality_angle`, `recommended_commentary_seed` for each | 2 h |
| 2.6 | Telegram digest bot (`tg_digest.py`) + cron at 7:30 a.m. | you | Bot posts the digest message format from `06-…md` to your DM successfully | 1 h |
| 2.7 | **Hand-craft 5 posts end-to-end manually** to validate format | you | 5 MP4s + captions exist in a local folder, manually posted to brand IG and YT (do not use the automated render yet) | 8 h (1.5 h per post including phone upload) |
| 2.8 | Write a one-page learnings doc from the 5-post test (what felt right, what felt forced) | you | `decisions.md` updated with format findings; `voice.md` may be revised | 1 h |
| **Total week 2** | | | | **~20 hours** |

### 2.3 Phase 1 acceptance gate

Before moving to Phase 2, all of the following must be true:

- [ ] VPS up for ≥7 consecutive days with no manual intervention.
- [ ] Notion `Items` DB has ≥500 rows ingested without dedup misses.
- [ ] n8n filter/rank flow has run for ≥48 hours, producing 5–10 approval-queue rows/day.
- [ ] You've manually approved at least 5 of those rows and would have shipped them (gut-check that the ranker is finding signal, not noise).
- [ ] 5 hand-crafted posts are live on IG and YT. Each has ≥10 s of original commentary on screen or voiceover (anchor claim #9 dry-run).
- [ ] You can articulate, in one sentence, what the channel's editorial wedge is. (If you can't, don't proceed — the wedge is the brand voice; everything else amplifies it.)

If any of these fail, do not start Phase 2. Iterate on Phase 1 until they pass.

---

## 3. Phase 2 — Pipeline build (weeks 3–6)

**Goal:** wire ingestion → filter → drafting → rendering → queue end-to-end, run **daily test-renders** until 14 consecutive automated posts pass the §legal-policy compliance checklist, then start daily public posting.

### 3.1 Tasks (weeks 3–4) — drafting + screenshot + audio

| # | Task | Acceptance criteria | Time |
|---|---|---|---|
| 3.1 | Implement `src/drafting/schema.py` (Pydantic) + `client.py` (Anthropic call with prompt caching) per `03-drafting.md` | A test approved-row passes through `draft_one()` and produces a valid `Draft` object | 4 h |
| 3.2 | Implement Haiku judge `judge.py` with the `verdict` tool; wire `draft_and_gate()` for retry-once on failure | 10 sample drafts judged; ≤2 fail (paraphrase / length); failures retry and pass on second attempt | 2 h |
| 3.3 | Verify prompt caching is hitting (`cache_read_input_tokens > 0` after first call in a 5-min window) | Log line shows ≥80% cache-read on calls 2–10 of a session | 30 min |
| 3.4 | Wire approval-gate worker: poll Notion for `Status=approved` rows every 5 min, call `draft_and_gate`, write to `drafts/YYYY-MM-DD/*.json` + Notion drafts mirror | An approved row turns into a saved draft within 6 minutes | 2 h |
| 3.5 | Set up Playwright for tweet screenshot capture per `04-asset-assembly.md` | `captureTweet(url)` produces a 1080×1350 PNG of a known live tweet without manual intervention | 3 h (X selectors are the slow part) |
| 3.6 | Build the React `<TweetCard>` fallback component (renders from source_meta) | Fallback is visually credible; auto-engages when Playwright fails 2 consecutive runs | 4 h |
| 3.7 | Curate 25–30 Pixabay tracks across `assets/music/{chill,hype,serious,neutral,curious}/` per `05-music-audio.md` | All tracks have entries in `assets/music/license.json`; selection script raises on missing entries | 2 h |
| 3.8 | Curate 15–20 freesound CC0 SFX | Same as above for `assets/sfx/license.json` | 1 h |
| 3.9 | Implement `select_music.py` with mood→folder + recent-7-skip + length-filter + license lookup | `select_track("neutral", 32.0)` returns a valid path with license metadata | 1.5 h |
| 3.10 | Wire ffmpeg two-pass loudnorm + sidechaincompress; produce `final_audio.wav` at -14 LUFS / -1 dBTP | LUFS check on 5 sample mixes lands within ±0.5 LUFS of -14 | 3 h |
| **Subtotal weeks 3–4** | | | **~23 hours** |

### 3.2 Tasks (weeks 5–6) — Remotion render + queue + first daily renders

| # | Task | Acceptance criteria | Time |
|---|---|---|---|
| 3.11 | Set up Remotion project on the Mac per `04-asset-assembly.md` `package.json` | `npx remotion preview src/index.ts` opens the editor; defaultProps render visually | 2 h |
| 3.12 | Build `AINewsReel.tsx` composition: hook (0–2 s) → ScreenshotPanZoom (2–14 s) → CommentaryCard (14–30 s) → CtaCard | A render with sample props produces a 30 s 1080×1920 MP4 visible in QuickTime | 6 h |
| 3.13 | Add `<CaptionTrack>` overlay reading from word-level captions JSON | Captions appear in sync on a known-good test; misalignment ≤200 ms | 3 h |
| 3.14 | Implement `pipeline.py` orchestrator: TTS → captions → screenshot → render → loudnorm → thumbnail → sink | One command: `python pipeline.py 5bf3ce` produces `queue/YYYY-MM-DD/5bf3ce/{final.mp4, thumbnail.jpg, caption.md, metadata.json}` | 4 h |
| 3.15 | Cloudflare R2 bucket; upload helper that returns the public URL | A 10 MB MP4 uploads in <5 s; URL returns 200 | 1 h |
| 3.16 | `enqueue_post()` writes to Notion queue DB with R2-hosted external file URL | A finished render appears as a Notion row in <30 s after `pipeline.py` exit | 1.5 h |
| 3.17 | **Run 14 consecutive automated renders, gate every one against the per-post compliance checklist** in `legal-policy-hardening.md` §2 | 14/14 pass all 9 checks before publish; QA log committed to git | 7 days × 30 min review = 3.5 h |
| 3.18 | First 7 public posts (1/day for first week of Phase 2 daily cadence) — manual posting per `06-…md` posting workflow | 7 IG Reels + 7 YT Shorts live; all rows in Notion flipped to `Status=posted` with URLs | 7 days × 8 min = 1 h |
| **Subtotal weeks 5–6** | | | **~22 hours + 7 days × 8 min posting** |

### 3.3 Phase 2 acceptance gate

Before moving to Phase 3, all of the following must be true:

- [ ] An approved Notion row reliably becomes a queued MP4 in <30 minutes wall-clock end-to-end.
- [ ] 14 consecutive automated renders passed the per-post compliance checklist on first attempt.
- [ ] 7 daily public posts live; no Content ID claims; no DMCA notices; no IG demotion warnings.
- [ ] Drafter's `originality_pass` rate ≥90% on first attempt (judge gate); your manual edit rate ≤30% of captions.
- [ ] LUFS / true-peak / duration QA passes automatically on every render (failures fail loud).
- [ ] The total cost-of-pipeline this month is within $5 of the recommended baseline ($16–22/mo). If higher, find the leak (most likely Anthropic API misconfigured cache, or ElevenLabs char overage).
- [ ] Total time-from-approval-to-posted is documented as a self-reported median and is ≤15 minutes.

If acceptance fails, hold at the current cadence and fix root causes — don't push to 3/day with a leaky pipeline.

---

## 4. Phase 3 — Public launch (weeks 7–8)

**Goal:** consistent daily posting at 3/day cadence, baseline metrics measured, first feedback loop closed.

### 4.1 Tasks (weeks 7–8)

| # | Task | Acceptance criteria | Time |
|---|---|---|---|
| 4.1 | Ramp from 1/day to 3/day over week 7 (1 → 1 → 2 → 2 → 3 → 3 → 3) | 14 posts shipped in week 7; no dropouts; manual post time stays <15 min/day | 14 × 8 min = 2 h |
| 4.2 | Sustain 3/day cadence for week 8 (21 posts) | 21 posts shipped; no QA failures | 21 × 8 min = 3 h |
| 4.3 | First weekly analytics export (Sunday end of week 7): IG Insights CSV + YT Studio CSV → drop in `weekly-analytics` Notion DB | Sunday 8 a.m. CSV files in Notion, joined to queue DB by post_id | 30 min |
| 4.4 | Implement `feedback_loop.py` weekly cron per `06-…md` Step 6 | First run produces `few_shot_top.json` and `topic_downweights.json` from week 7's data | 3 h |
| 4.5 | Wire drafter to read `few_shot_top.json` at prompt-construction time (rotates few-shots monthly + after each weekly run) | Drafter's prompt now contains 10 dynamic few-shots from real top-quartile posts | 1 h |
| 4.6 | Wire ranker to read `topic_downweights.json` (subtract -0.1 logit per recent bottom-quartile occurrence per topic, 14-day window) | Ranker's effective scores reflect prior-week feedback | 1 h |
| 4.7 | Set up bio link via dub.co (or self-hosted Yourls); UTM template `?utm_source={ig|yt}&utm_medium=shorts&utm_campaign=daily&utm_content={post_id}` | Clicks on bio link land at Beehiiv signup with UTMs intact | 1.5 h |
| 4.8 | Set up GA4 on Beehiiv landing page | First newsletter signup attributed to `utm_source=ig` or `yt` shows in GA4 | 1 h |
| 4.9 | Disclose AI-narration in caption footer per `legal-policy-hardening.md` §8 ("(AI-narrated · script reviewed by a human)") | Footer present on all 21 week-8 posts | included in normal posting |
| 4.10 | **Read** `legal-policy-hardening.md` §10 quarterly cadence; mark calendar reminders | Calendar entries exist for re-reading YT policy on day +90, +180, +270 | 10 min |
| **Total Phase 3** | | | **~12 hours** |

### 4.2 Phase 3 acceptance gate

By end of week 8, all of the following must be true:

- [ ] 35 posts shipped (14 in week 7 + 21 in week 8) — public, with original commentary on every one.
- [ ] Baseline metrics captured: IG reach/saves/shares, YT impressions/views/VTR/avg view duration, bio-link clicks, newsletter signups.
- [ ] Feedback loop has run twice and produced two iterations of `few_shot_top.json`.
- [ ] No content-policy actions taken against the channel.
- [ ] Manual posting time median ≤12 min/day for 3 posts.
- [ ] Newsletter has at least 5 signups attributed via UTM.

If feedback loop is showing convergent quality (top-quartile examples reinforce the channel's wedge), proceed to Phase 4. If it's diverging or noisy, troubleshoot before optimizing.

---

## 5. Phase 4 — Optimize (weeks 9–12)

**Goal:** apply feedback signal, A/B test the few high-leverage variables, measure conversion to newsletter / affiliates, and decide via the decision gates whether to double down, pivot, or shut down.

### 5.1 A/B tests to run

Run one experiment at a time (so signal is clean), each for 2 weeks (28+ posts per arm).

| Experiment | Hypothesis | Variants | Primary metric |
|---|---|---|---|
| **Format A/B (week 9–10)** | A talking-head insert in the first 2 s outperforms a text-only hook for IG retention | A: text hook (current); B: 1.5 s of operator-recorded face + text hook | IG 3-second view-through rate |
| **CTA placement A/B (week 10–11)** | First-comment CTA (paper link + bio nudge) outperforms caption-end CTA for newsletter clicks | A: CTA in caption end; B: CTA as first comment | Bio-link clicks per 1K reach (UTM-tagged) |
| **Music mood A/B (week 11–12)** | "Neutral" mood music outperforms "hype" for retention on model-release news | A: neutral; B: hype | YT Avg View Duration |
| **Voiceover length A/B (passive — collect data, no UI change)** | Voiceover scripts of 25–35 s outperform 35–45 s | Naturally occurring — instrument and analyze | YT VTR + IG saves+shares |

### 5.2 Optimization tasks

| # | Task | Acceptance |
|---|---|---|
| 5.1 | Build a one-page "weekly summary" auto-generated each Sunday and DM'd via Telegram | Telegram message at Sunday 9:30 a.m. with KPI table per §6 below |
| 5.2 | Run experiment 1 (Format A/B); compute statistical significance with chi-square or Mann-Whitney U on 28+ posts each | Decision recorded; loser arm dropped; winner becomes default |
| 5.3 | Run experiment 2 (CTA placement) | Same |
| 5.4 | Run experiment 3 (Music mood) | Same |
| 5.5 | Implement `caption_edited` flag in queue DB to capture operator's manual edits as fine-tuning data | Edits logged for ≥21 posts; reviewed for patterns |
| 5.6 | Apply `caption_edited` patterns back to `voice.md` (e.g. if you keep cutting the word "essentially," ban it) | voice.md updated with 3+ new "Never" rules from real data |
| 5.7 | Quarterly re-verification (per `legal-policy-hardening.md` §10): re-read YT Inauthentic Content policy, refresh Anthropic / ElevenLabs / Hetzner pricing, re-test 1 music track in a private YT upload | Notes appended to `decisions.md`; pricing in `cost-optimization.md` updated if anything moved |
| 5.8 | First newsletter issue published | Issue #1 sent to ≥10 subs |
| 5.9 | First affiliate or sponsorship inbound triaged (don't accept anything below your minimum bar; document the bar) | "Sponsorship floor" decision recorded in `decisions.md` |
| **Total Phase 4** | | **~12–18 hours over 4 weeks** |

---

## 6. Decision gates

At the end of Phase 4 (day 90), run a structured retrospective. The output is one of three actions:

### 6.1 Double down (continue + invest)

**Trigger any two of:**
- IG followers ≥1,000.
- YT subs ≥1,000.
- Sustained avg YT VTR ≥30%.
- Newsletter subs ≥50 with ≥1 issue published.
- Sponsorship inbound (any size).
- Top-quartile post performance is repeatable (top quartile in week N predicts top quartile in week N+1 above chance).

**Actions on double-down:**
- Upgrade music to Uppbeat Premium ($7) or Epidemic Sound Personal ($9–12) per ADR-005 / `cost-optimization.md` §5.
- Optionally add Opus 4.x for ~3 "hero" posts/week.
- Begin tracking conversion-to-newsletter as the primary KPI; videos become a customer-acquisition cost.
- Plan Phase 5 (months 4–6): newsletter monetization, paid-education products, job board.

### 6.2 Pivot format (continue with major change)

**Trigger:**
- Posting cadence held but engagement metrics flat or declining over weeks 9–12.
- Manual posting time creeping above 15 min/day.
- A/B tests indicate the current format hits a ceiling.

**Pivot options to evaluate:**
- Add a face-cam talking-head insert layer (raises Inauthentic-Content compliance ceiling further; raises operator effort).
- Switch from screenshot-driven to chart-driven (Manim or Remotion charts of benchmark numbers).
- Switch from daily news → weekly explainers (longer scripts, fewer posts, higher per-post quality).
- Switch primary platform (e.g., focus YT Shorts only if IG reach collapses, or vice versa).

**Actions on pivot:**
- Pick one pivot. Run it for 30 days at 1/day cadence. Re-measure. New decision gate at day 120.

### 6.3 Shut down (stop)

**Trigger any two of:**
- IG followers < 250 after 90 days of consistent posting.
- YT subs < 100.
- Avg YT VTR < 20% (suggests the format isn't holding viewers).
- Manual posting time consistently >25 min/day (operator burnout risk).
- A copyright strike landed and survival cost (re-render history, account hygiene) outweighs continued investment.
- Personal life makes 5–10 min/day untenable.

**Actions on shutdown:**
- Stop posting; archive Notion DBs to git as JSON.
- Keep the Hetzner VPS for 30 days (in case you want to restart) then destroy.
- Keep voice.md + drafts/ archive — they have value as training data for future projects.
- Cancel ElevenLabs subscription. Pause Anthropic billing.
- Total sunk cost in this scenario: ~$60–90 + ~80 hours of operator time. Treat it as research, not failure.

---

## 7. Weekly KPI dashboard

A single Notion / Sheets page rendered every Sunday morning. Source: weekly analytics CSV import. Telegram-DM'd as a digest.

| KPI | Definition | Phase 1 target (wk 1–2) | Phase 2 (wk 3–6) | Phase 3 (wk 7–8) | Phase 4 (wk 9–12) | Notes |
|---|---|---|---|---|---|---|
| Posts published | Count where Status=`posted` | 5 over 14 days (manual) | 14 over 4 weeks (1/day) | 35 over 2 weeks (ramping to 3/day) | 84 over 4 weeks (3/day) | The system's heartbeat |
| Drafts produced | Count where Status≥`drafted` | n/a | 30 / week | 25 / week | 25 / week | Should slightly exceed posts (some get rejected) |
| Approval rate | approved / proposed-by-ranker | n/a | ≥40% | ≥50% | ≥55% | Rising = ranker is learning your taste |
| Originality-pass rate (judge gate) | first-attempt pass | n/a | ≥85% | ≥90% | ≥92% | Bumping = drafter prompt is converging |
| Pipeline cost | $/mo from Anthropic + ElevenLabs + R2 | <$10 | $15–22 | $18–22 | $18–22 | Watch for cache misses spike |
| Operator time | self-reported min/day for posting | n/a | ≤10 min | ≤12 min (3 posts) | ≤10 min | Upgrade trigger if > 30 min sustained |
| IG reach (weekly sum) | Sum across week's posts | n/a | ≥500 | ≥2K | ≥10K | Anchor: T1 target 20K/wk |
| IG saves+shares per post | Average | n/a | ≥3 | ≥5 | ≥15 | Anchor: T1 target ≥25 (we're below T1) |
| IG follower delta | Net new | 0 (no posts yet) | +10/wk | +25/wk | +75/wk | Anchor: T1 target +200/wk |
| YT impressions (weekly sum) | Sum | n/a | ≥1K | ≥5K | ≥25K | Anchor: T1 target 50K/wk |
| YT views (weekly sum) | Sum | n/a | ≥250 | ≥1.5K | ≥7.5K | Composite of impressions × CTR × VTR |
| YT avg VTR | views / impressions | n/a | ≥20% | ≥25% | ≥30% | Single biggest discriminator of YT growth |
| YT avg view duration | seconds | n/a | ≥12 s | ≥15 s | ≥18 s | Reflects hook + retention |
| YT subs delta | net new | 0 | +5/wk | +25/wk | +75/wk | Anchor: T1 target +200/wk |
| Bio-link clicks (UTM) | Sum across IG + YT | 0 | ≥10/wk | ≥25/wk | ≥75/wk | Newsletter funnel TOFU |
| Newsletter signups (UTM-attributed) | net new | 0 | ≥3/wk | ≥10/wk | ≥30/wk | The actual monetizable metric |
| Content-policy issues | count of strikes/claims | 0 | 0 | 0 | 0 | Any non-zero is a P0 incident |
| Top post (by composite score) | highest-saves+shares post of the week | n/a | logged | logged | logged | Feeds drafter few-shots |
| Bottom post (by composite score) | lowest of the week | n/a | logged | logged | logged | Feeds ranker downweights |

The targets are deliberately conservative compared to the anchor digest's published Tier 1 numbers (`06-…md` Step 7 KPI table). Phase 4 ≈ anchor T0–T1 transition; the anchor's "T1 (wk 5–12)" values are the right Phase 5+ aspirations after a ramp.

---

## 8. Time investment estimate per phase

| Phase | Calendar | Operator hours | Hourly breakdown |
|---|---|---|---|
| Pre-launch (week 0) | 1 week | ~8.5 h | 8.5 h front-loaded |
| Phase 1 — Foundation (weeks 1–2) | 2 weeks | ~31.5 h | 11.5 h week 1 + 20 h week 2 |
| Phase 2 — Pipeline build (weeks 3–6) | 4 weeks | ~50 h build + ~5 h posting | ~12.5 h/week build, +8 min/day posting last 2 weeks |
| Phase 3 — Public launch (weeks 7–8) | 2 weeks | ~12 h | ~6 h/week (3 h posting + 3 h analytics + iteration) |
| Phase 4 — Optimize (weeks 9–12) | 4 weeks | ~16 h + ~14 h posting | ~4 h/week experiment design + 8 min/day posting |
| **Total 90-day operator effort** | **13 weeks** | **~120–135 hours** | Heavy front-load; tapers to ≤10 min/day by week 13 |

This excludes the YT API audit calendar latency (1–4 weeks) which runs in background.

After day 90, sustained operator time at 3 posts/day should be:
- ~10 min/day posting
- ~30 min/week analytics review
- ~30 min/month re-verification
- ~2–4 hours/month maintenance (RSSHub Twitter route fixes, occasional drift in selectors, A/B test setup)

Total recurring: ~5–8 hours/month — well inside any reasonable solo budget.

---

## 9. Risk register for execution

Mirrors the architectural and legal risks but scoped to *execution* — the things that can blow up the timeline, not just the system in production.

| # | Execution risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| 1 | YT API audit gets denied/delayed > 6 weeks | Medium | Forces continued manual posting (already the plan); only matters if Phase 5 wants automation | Apply day 1 (pre-launch §1.2 #5); manual stays viable indefinitely |
| 2 | RSSHub Twitter route breaks during Phase 1, no X data for days | High (anchor §7.4 risk #2) | Misses ~30% of the source pool | `fetchTweetsByHandle()` abstraction (ADR-010); Apify burst budget reserved at $20/mo cap |
| 3 | Anthropic API outage during Phase 2 build | Low | Day-of stoppage on drafting | `LLM_PROVIDER` env var; GPT-4o failover path documented in `03-…md` |
| 4 | Operator can't write 5 example drafts in week 0 (writer's block) | Medium | Drafting layer can't start | Use 5 *real published* AI-news shorts from another channel as scaffolding examples; replace with own drafts as you ship |
| 5 | Remotion build takes longer than 8–16 hours | Medium-high | Phase 2 slips | Time-box: if not done in 20 hours, drop to **Path B** Creatomate ($41/mo) and revisit — accept the cost as the price of unblocking |
| 6 | Posting from phone hits an unforeseen IG/YT mobile bug | Low | Day-of stoppage on a single post | Documented fallback: post from desktop browser instead; iCloud Drive provides desktop file access |
| 7 | Newsletter signups stay at zero for weeks 7–8 | Medium | Phase 4 monetization plan loses its first leg | Add a stronger CTA in voice.md ("Click bio for the daily AI digest — free, 5 min/day"); A/B placement in Phase 4 |
| 8 | First Content ID claim on a Pixabay track | Medium | 7-day revenue drag on one post | License audit trail in `assets/music/license.json` makes dispute take 30 seconds; trigger to upgrade to Uppbeat Premium |
| 9 | Operator burnout in week 5–6 (build fatigue) | Medium | Phase 2 slips | Build cadence: 2 weekend afternoons + 2 weekday evenings/week; do not push to 7-day work cycles; the channel is a 2-year project, not 90 days |
| 10 | A "viral" post lands during Phase 2 before pipeline is ready, attention wasted | Low | Suboptimal moment | Don't promote on personal accounts until end of week 6; build privately |
| 11 | Critical Notion outage during a posting morning | Low | Single posting day missed | Telegram digest message contains the captions inline; you can post from the Telegram message if Notion is down |
| 12 | Cost runaway on Anthropic during prompt-cache misconfiguration | Medium | $30+ surprise bill | $0.50/day alert in console; daily spend log in `metadata.json`; halt-script checks budget before each call |
| 13 | YT Inauthentic Content reviewer flags an early post during YPP application (when applying later) | Low-medium | YPP delayed | Phase 1's 5 hand-crafted posts are the dry run; the per-post compliance checklist is the ongoing defense |
| 14 | Personal life event consumes 2+ weeks of expected execution time | Medium | Timeline shifts | This roadmap is a calendar guide; substitute "weeks since pre-launch" for "calendar weeks." Nothing about the architecture is time-bound. |

---

## 10. Reading order for execution

When you sit down to execute this plan:

1. Open `architecture/architecture.md` §1 (TL;DR) and §6 (Solid Solo archetype). Re-confirm the stack.
2. Open this file. Mark the current week.
3. Open the layer file for the layer you're building this week (e.g., week 1 → `01-ingestion.md`; week 3 → `03-drafting.md`).
4. Open `tool-decision-matrix.md` §5 if you need to confirm a specific tool pick.
5. Open `legal-policy-hardening.md` §2 every Sunday during weeks 5+ to gut-check the past week's posts.

Don't over-read. The corpus is exhaustive on purpose; you'll re-read as needed when something breaks. The reading-order recommendation in `README.md` §5 is the long version; this is the short.

---

*Re-verify all UNVERIFIED pricing and policy claims at vendor pricing pages and `support.google.com/youtube/answer/1311392` quarterly. The single binding constraint — that pure tweet-screenshot+music is YPP-ineligible — is verified; the entire execution plan is built around it. Plan around it.*

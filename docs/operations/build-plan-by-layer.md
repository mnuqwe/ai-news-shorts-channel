# Build Plan — Layer by Layer, In Order

> Project: ai-news-shorts | Document: operations/build-plan-by-layer.md | Last updated: 2026-06-06
> Companion to (and supersedes for sequencing): `operations/execution-plan.md`
>
> **Philosophy:** ship the smallest version of each layer that lets you publish a real Reel/Short. Anything that can be done manually for now → leave it manual. Automate only when manual cost > automation cost. Validate format and audience before infra.

---

## How to read this doc

Each layer is broken into **3 stages**:

- **M (manual)** — what you do by hand for the first 1–4 weeks. Zero code. Validates the format.
- **S (semi-auto)** — minimum scripts/tools needed once manual is the bottleneck.
- **F (full)** — everything in the layer doc; only build when volume justifies it.

For each task: **status checkbox**, **estimated effort**, **dependency on prior tasks**, **acceptance criterion** (how you know it's done), **defer-if** (when to skip).

The order below is **sequential by phase**, not by layer. Phase 0 ships your first Reel. Phase 4 is "fully automated."

---

## TL;DR — the whole plan in 10 lines

| Phase | Goal | Duration | Layers in scope | Output |
|---|---|---|---|---|
| **Phase 0** | First post live, manually | Day 1–2 | All 6 layers in MVP-manual mode | 1 Reel posted to a test IG account |
| **Phase 1** | 5 manual posts, learn format | Week 1 | Layer 1, 6 stay manual; Layer 3, 4 get scaffolding | Format & voice locked. 5 posts. |
| **Phase 2** | Wire the cheap layers | Week 2–3 | Layer 4 (assembly) automated; Layer 5 (music) curated; Layer 6 queue | Render-on-command working |
| **Phase 3** | Wire ranking + drafting | Week 4–5 | Layer 2 (filter/rank) + Layer 3 (drafting) via Claude Code | Daily 10-min ritual end-to-end |
| **Phase 4** | Wire ingestion last | Week 6+ | Layer 1 (RSSHub on VPS) | Hands-off ingestion → review |
| **Phase 5** | Optional automation | Month 3+ | Auto-posting, analytics dashboard | Operator time < 5 min/day |

**Why this order:** the prior `execution-plan.md` started with "set up VPS + RSSHub" (infra-first). That risks 2 weeks of yak-shaving before you've ever published a Reel. **This plan flips it: post first, infra last.** The first post can be made entirely by hand in 2 hours. If you don't like the format after 5 manual posts, you've spent a weekend, not 2 months.

---

## Phase 0 — First post in 2 hours (Day 1–2)

**Goal:** publish one real Reel + one real Short to a fresh test account, fully manual end-to-end. Find out what's hard.

**Pre-req decisions** (write each on one line in `decisions.md`):
- [ ] Channel handle (same on IG + YT). Pick something searchable. Test availability across both.
- [ ] Account type: Business or Creator (you'll need Business for IG insights API later — pick Business).
- [ ] Voice (one sentence): e.g., "Sober, useful, builder-focused AI-news. Less hype than @rowancheung."
- [ ] First niche slice: pick ONE corner of AI news (model releases, tool launches, research papers, or company news). Don't do all four. You'll narrow this further in week 2.

### Layer-by-layer manual tasks

#### Layer 1 — Ingestion (M)
- [ ] **Task 1.1.M:** Open arxiv, X, HuggingFace Daily Papers, r/LocalLLaMA in browser tabs. Pick ONE story you genuinely have an opinion on. (Effort: 30 min) Acceptance: a single URL pasted into a notes file with a 2-line "what's interesting about this" note.
- [ ] **Task 1.2.M:** Take a screenshot of the source — full credit visible (handle, timestamp). (Effort: 5 min) Acceptance: a clean PNG saved to `~/Desktop/post-001/source.png`.

#### Layer 2 — Filter/Rank (M, trivial)
- [ ] **Task 2.1.M:** No filtering needed for one story. Skip this layer entirely. (Effort: 0)

#### Layer 3 — Drafting (M)
- [ ] **Task 3.1.M:** Open Claude Code in `~/Desktop/post-001/`. Paste the source URL/text + your one-line opinion. Ask: "Draft a 30-second voiceover script + on-screen 'why this matters' bullet + IG caption with 8 hashtags + YT title 60 chars max. Mandatory: include my original take in one sentence." (Effort: 15 min including 1 revision pass) Acceptance: 4 fields filled in `draft.json` or just a markdown note.

#### Layer 4 — Asset Assembly (M)
- [ ] **Task 4.1.M:** Use **CapCut on phone** (or Mac CapCut desktop) to assemble:
  - 1-sec intro card (just the headline, big text)
  - The X/blog screenshot, pan-zoom for 8 sec
  - Voiceover (record yourself on phone OR use your phone's built-in TTS / use Mac's built-in `say` command + import — quality is fine for first post)
  - Burned-in captions (CapCut auto-generates from the voiceover)
  - 1-sec end card with "Follow for daily AI news"
  - Free CapCut music bed
  Total: 30–45 sec. (Effort: 45–60 min the first time, 20 min the second time) Acceptance: a 9:16 1080×1920 MP4 on your phone.
- **Defer-if:** never. This is the layer you cannot skip; this is the actual product.

#### Layer 5 — Music (M)
- [ ] **Task 5.1.M:** Use a CapCut royalty-free track tagged "podcast" or "documentary." (Effort: included in 4.1.M) Acceptance: track has a "commercial use OK" mark or is from CapCut's free library.
- **Defer-if:** never for the first post; switch to Pixabay Music for post 5+.

#### Layer 6 — Posting & Feedback (M)
- [ ] **Task 6.1.M:** Post to IG Reels from phone. Caption from drafts. Save to a "first 30 posts" highlight. (Effort: 5 min) Acceptance: live Reel.
- [ ] **Task 6.2.M:** Post the same MP4 to YT Shorts. Tweak title for YT (more keyword-y). (Effort: 5 min)
- [ ] **Task 6.3.M:** Open a paper notebook (or a Notion page). Track: views @ 24h, likes, follows, saves, comments. (Effort: 2 min/day for 7 days)
- **Defer-if:** never. The data from this is what tells you whether to keep going.

### Phase 0 success criteria
- [ ] 1 Reel + 1 Short live.
- [ ] 7-day analytics captured.
- [ ] You have a clear feeling about: did the format land? Did *you* enjoy making it? Did anyone react?
- [ ] Time spent: ~3–4 hours total over 2 days.

**Phase 0 decision gate:** if you hated making the post, or it took >6 hours, **don't proceed to Phase 1.** Either change the format (go even simpler — text-on-screen no-voice carousel) or shelve the project.

---

## Phase 1 — 5 manual posts, lock the format (Week 1)

**Goal:** find your repeatable 30-min-per-post workflow. Identify which steps you'll automate first.

### Tasks

#### Cross-cutting
- [ ] **Task P1.1:** Set up `~/Desktop/workspace-hub/personal/ai-news-shorts-channel/` (separate from the docs folder) for actual posts. Subfolders: `posts/`, `assets/`, `scripts/`. Initialize git locally. (Effort: 15 min)
- [ ] **Task P1.2:** Write `voice.md` (one page) — the same one-line voice from Phase 0, plus 5 "always do" rules and 3 "never do" rules. Commit it. (Effort: 30 min) Acceptance: file exists; 50–500 words; based on what you've written by hand for posts 1–2.
- [ ] **Task P1.3:** Save your first 2 posts as canonical "few-shot examples" in `voice/examples/` (filename `001-<topic>.md` with input + output). (Effort: 20 min)

#### Layer 1 (still manual)
- [ ] **Task L1.P1.1:** Bookmark a "morning rounds" set of 5 sources you'll check daily. Examples: HF Daily Papers, OpenAI X timeline via Tweetdeck/X-list, r/LocalLLaMA top-of-day, AI Today newsletter, your Sage account. (Effort: 30 min) Acceptance: a bookmark folder or X list.
- [ ] **Task L1.P1.2:** Decide your minimum publishing cadence (1/day or 3/week). Write it in `decisions.md`. (Effort: 5 min)

#### Layer 3 (light automation begins)
- [ ] **Task L3.P1.1:** Author Claude Code slash command `/draft-from-url` in `~/.claude/commands/draft-from-url.md`. Reads `voice.md` + `voice/examples/` + a URL/text input → outputs draft JSON to `posts/<date>/draft.json`. (Effort: 45 min — half is testing) Acceptance: running `/draft-from-url <url>` in Claude Code produces a usable draft in <2 min.
- [ ] **Task L3.P1.2:** Refine the slash command after each post — every revision you make by hand is signal. Keep 5 examples in `voice/examples/`. (Effort: 10 min/post for 5 posts = 50 min over the week)

#### Layer 4 (still CapCut)
- [ ] **Task L4.P1.1:** Build a CapCut **template** with your intro card, lower-third style, and end CTA card already styled. Save as a reusable project. (Effort: 90 min one-time) Acceptance: new posts from this template = 15 min of editing, not 60.

#### Layer 5
- [ ] **Task L5.P1.1:** Curate 5 Pixabay Music tracks tagged by mood (chill/hype/serious/neutral/intro). Download to `assets/music/`. Verify each has a "Pixabay license" / "free for commercial use" marker. Create `assets/music/license.json` with the URL + license note for each. (Effort: 30 min) Acceptance: 5 MP3 files + a license JSON.

#### Layer 6
- [ ] **Task L6.P1.1:** Create a Notion DB called "Posts Queue" with columns: title, source_url, status (draft/queued/posted), platform (IG/YT/both), posted_at, views_24h, likes, follows, comments, notes. Use the [schema in 06-manual-posting-feedback.md §X — search "Sample Notion DB schema"]. (Effort: 30 min)
- [ ] **Task L6.P1.2:** Manual analytics ritual — Sunday evening, open Notion, fill in the views/likes/follows columns for last 7 days of posts. (Effort: 15 min/week)
- [ ] **Task L6.P1.3:** After 5 posts, write a 1-page **"what I learned"** retrospective: which format hooks worked, which fell flat, which sources were too thin to make a post from, how long each step actually took. (Effort: 30 min) **This is the input to the rest of the plan.**

### Phase 1 success criteria
- [ ] 5 posts live (over 7–10 days).
- [ ] Per-post operator time: down from 3 hours (post 1) to <30 min (post 5).
- [ ] `voice.md` + `voice/examples/` cover at least 3 styles (e.g., "model release", "research paper", "tool launch").
- [ ] You know which step is the bottleneck. (Most likely: drafting, asset assembly, or sourcing.)

**Phase 1 decision gate:** if avg view-through rate < 30% on Reels by post 5, **change format before automating anything**. Don't automate a format that's not working.

---

## Phase 2 — Automate Asset Assembly + Music (Week 2–3)

**Goal:** the slowest manual step (CapCut editing, ~15–20 min/post) becomes a single render command (~2 min/post unattended).

### Tasks

#### Layer 4 — Asset Assembly (S → F)
Order matters here — each step builds on the last.

- [ ] **Task L4.P2.1 (1 hour):** Install Remotion locally. `npx create-video` → pick the React TypeScript template → render the default `<HelloWorld>` to confirm it works. (Effort: 30 min once Node is set up.) Acceptance: `npx remotion render` produces an MP4.
- [ ] **Task L4.P2.2 (3–4 hours):** Build your "Reel template" Remotion composition that takes a JSON input matching your `draft.json` schema and renders:
  1. Intro card (1s) with headline
  2. Screenshot card (8–15s) with pan-zoom on `source.png`
  3. Commentary card (3–5s) with your "why this matters" bullet
  4. End CTA card (1s)
  5. Burned-in captions over the whole thing
  Acceptance: `npx remotion render src/index.ts ReelComposition out.mp4 --props=$(cat draft.json)` produces a publishable MP4 from a draft.
  **Reference:** `layers/04-asset-assembly.md` §"Concrete code/config snippets" has the scaffolding. Adapt, don't rewrite from scratch.
- [ ] **Task L4.P2.3 (1 hour):** Install Kokoro for TTS. `pip install kokoro soundfile`. Test with a 30-second sample script. Pick 1 voice you'll standardize on (e.g., `af_alloy` or `am_michael`). Add the call to your render script. (Effort: 30 min for install, 30 min to integrate.) Acceptance: `python tts.py "your script here"` produces voiceover.mp3 in real time on your Mac. **Defer-if:** install is broken on day-1 → use Mac's built-in `say -o` command as a stopgap, retry Kokoro later.
- [ ] **Task L4.P2.4 (1 hour):** Install faster-whisper for captions. `pip install faster-whisper`. Run on a sample voiceover.mp3 → produce word-level JSON → feed into Remotion captions component. Acceptance: captions appear in the rendered MP4 and are word-aligned. **Defer-if:** Remotion captions component is too fiddly → fall back to CapCut auto-captions on the rendered MP4 (manual step, 5 min/post). Re-attempt automation in Phase 3.
- [ ] **Task L4.P2.5 (45 min):** Write `scripts/render.sh` (or `render.py`) that ties it all together: takes a `draft.json` → calls Kokoro → calls Whisper → calls Remotion → outputs `final.mp4`. (Effort: 30 min once each piece works individually.) Acceptance: `./render.sh posts/2026-06-12/` produces the publish-ready MP4.

#### Layer 5 — Music (S)
- [ ] **Task L5.P2.1:** Add `mood` field to your draft schema. Update `/draft-from-url` slash command to set it (chill/hype/serious/neutral). (Effort: 15 min)
- [ ] **Task L5.P2.2:** Update `render.sh` to randomly pick a track from `assets/music/<mood>/` and mix at -18 LUFS with sidechain ducking. ffmpeg one-liner — copy from `layers/05-music-audio.md` §"Sample ffmpeg command". (Effort: 30 min) Acceptance: rendered MP4 has appropriate-mood music ducking under voiceover.
- [ ] **Task L5.P2.3:** Grow music library to 15 tracks (3 per mood × 5 moods). Pixabay Music. Update `license.json`. (Effort: 30 min)

#### Layer 6 — Posting (still manual, but with handoff)
- [ ] **Task L6.P2.1:** Configure `render.sh` to put the final MP4 + caption.txt into a Dropbox / iCloud folder synced to phone. (Effort: 15 min) Acceptance: after running `render.sh` on Mac, you can open phone's Dropbox app, see the MP4, post immediately.
- [ ] **Task L6.P2.2:** Add a Notion automation: when you mark a row "posted", auto-fill `posted_at`. Optional: zapier/make-style automation. Not critical. (Effort: skip for now.)

### Phase 2 success criteria
- [ ] You can produce 1 publishable Reel in **<10 min** end-to-end (manual sourcing, Claude Code drafting via slash command, automated render, manual post).
- [ ] Renders are deterministic — the same draft.json produces byte-for-byte the same MP4.
- [ ] You've published 10–15 total posts.

**Phase 2 decision gate:** if Remotion learning curve has eaten more than 2 weekends and you haven't shipped a render yet, **fall back to Path B (Creatomate, $41/mo)** for now and revisit Remotion in 3 months. Cost overruns are cheaper than projects that stall.

---

## Phase 3 — Automate Filter/Rank + Drafting fully (Week 4–5)

**Goal:** morning ritual is now: "open Claude → run 3 slash commands → review 3 drafts → post." No manual sourcing required after this phase.

### Tasks

#### Layer 1 — Ingestion (still partly manual!)
Important: **don't deploy RSSHub yet.** Instead, do "ingestion as a manual list."
- [ ] **Task L1.P3.1:** Create `data/raw/<date>.json` daily by hand (or via 1 cron-friendly Python script that pulls from Reddit `.rss`, arXiv RSS, and HF Daily Papers — these three are no-auth, free, fast). Skip X/Twitter for now. (Effort: 30 min one-time for the Python script. ~5 min/day for the 3-source pull.) Acceptance: a daily JSON file with ~20–50 items.
- **Defer-if:** even the 3-source script is too much → keep manually pasting URLs into a `today.txt` file. Re-attempt automation in Phase 4.

#### Layer 2 — Filter/Rank (S)
- [ ] **Task L2.P3.1:** Author Claude Code slash command `/rank-today`. Reads `data/raw/<date>.json` → writes `data/ranked/<date>.json` with top 5 scored. Spec is in `layers/02-filter-rank.md` §"Concrete code/config snippets". (Effort: 1 hour) Acceptance: running `/rank-today` returns 5 items ranked + reasoned, in <2 min.
- [ ] **Task L2.P3.2:** Add a duplicate filter against `data/posted/` (last 7 days). Simple: ask Claude to compare new items against `posted.txt` headlines and skip any close match. (Effort: 30 min) Acceptance: items already covered are flagged, not re-ranked.

#### Layer 3 — Drafting (F)
- [ ] **Task L3.P3.1:** Author Claude Code slash command `/draft-top-3`. Reads `data/ranked/<date>.json` → writes 3 `draft.json` files. (Effort: 45 min) Acceptance: 3 drafts in 2 min including all required fields.
- [ ] **Task L3.P3.2:** Author Claude Code slash command `/judge-drafts`. Reads the 3 drafts → critiques each on (a) entailment to source, (b) original commentary present, (c) length within bounds, (d) voice match to `voice.md`. (Effort: 30 min) Acceptance: judge output flags any draft that fails — you regenerate before rendering.

#### Layer 4 — Asset Assembly (no change from Phase 2)
- [ ] **Task L4.P3.1:** Author Claude Code slash command `/assemble-queue`. Loops over the approved 3 drafts → runs `render.sh` on each → puts MP4s into the synced Dropbox folder. (Effort: 30 min) Acceptance: one slash command produces 3 ready-to-post MP4s.

#### Layer 6 — Posting/Feedback
- [ ] **Task L6.P3.1:** Author the daily ritual checklist as `/post-checklist`. Renders a markdown checklist of the 3 MP4s + captions + a copy-paste-able caption block. (Effort: 30 min)
- [ ] **Task L6.P3.2:** Update Notion DB to auto-import drafts via an API webhook from your render script. (Effort: 1 hour — Notion API + simple Python.) **Defer-if:** complicates things → skip; copy-paste from the slash-command output is fine.

### Phase 3 success criteria
- [ ] Daily ritual: 10 min/day, 3 posts/day average.
- [ ] You've published 30–40 total posts.
- [ ] You have **at least 1 retrospective insight** that changed `voice.md` or the rank prompt.

**Phase 3 decision gate:** if at this point your channel has fewer than 100 followers across IG+YT after 30 posts, **stop adding automation; fix the format**. The compounding fix is at the format/voice layer, not at the pipeline layer. Run a content-only sprint for week 6.

---

## Phase 4 — Automate Ingestion (Week 6+)

**Goal:** you don't open browser tabs to source news. The pipeline does.

**Trigger to start Phase 4:** you've done 30+ posts AND you're spending >15 min/day on the manual ingestion step.

### Tasks

#### Layer 1 — Ingestion (S → F)
- [ ] **Task L1.P4.1:** Provision a $5 Hetzner CPX11 VPS (Ubuntu 22.04). (Effort: 30 min including SSH key setup.) Acceptance: SSH access, basic firewall (ufw allow 22, 80, 443).
- [ ] **Task L1.P4.2:** Install Docker + Docker Compose on the VPS. (Effort: 15 min)
- [ ] **Task L1.P4.3:** Deploy RSSHub via Docker Compose. Spec in `layers/01-ingestion.md` §"Concrete code/config snippets". Test 3 routes: Twitter, Reddit, HuggingFace. (Effort: 1–2 hours including troubleshooting Twitter rate limits.) Acceptance: `curl http://yourvps/twitter/user/openai` returns valid RSS XML.
- [ ] **Task L1.P4.4:** Add a list of 20 X handles + 5 newsletters + arXiv routes to a `feeds.yaml` file. Cron a Python script every 30 min that hits all of them, dedupes URL hashes, writes to `data/raw/<date>.json` on the VPS. (Effort: 2–3 hours) Acceptance: each morning you find 50–200 fresh items in the daily file with no manual effort.
- [ ] **Task L1.P4.5:** Sync `data/raw/` to your local Mac via rclone or a daily git pull. (Effort: 30 min)
- [ ] **Task L1.P4.6:** Add a fallback: if RSSHub returns empty for an X handle, log it; if 3 handles fail in a row, send a Telegram alert. (Effort: 30 min) **Defer-if:** complicates the cron → skip; check the daily file size as a manual canary.

#### Layer 2 — Filter/Rank
- [ ] **Task L2.P4.1:** Add embedding-based dedup using local `sentence-transformers/all-MiniLM-L6-v2`. Stores embeddings in SQLite. New items < 0.85 cosine to anything in last 30 days → drop. (Effort: 1 hour) Acceptance: when a story is covered by 3 different newsletters, only 1 reaches the LLM ranker.

### Phase 4 success criteria
- [ ] Ingestion is hands-off — wake up, raw items are waiting.
- [ ] Total daily operator time: 5–8 min (review + post).
- [ ] You've published 60–80 total posts.

**Phase 4 decision gate:** if 5+ days the VPS goes silent (e.g., RSSHub instance dies after a Twitter API change), **migrate the affected sources to Apify or back to manual**. Don't rebuild RSSHub repeatedly.

---

## Phase 5 — Optional automation (Month 3+)

Only do these if there's a specific operator-time pain point or a follower milestone.

### When to do what

| Trigger | Add | Why |
|---|---|---|
| Follower count > 1K on either platform | Apply for IG Creator/Business → Meta Graph API access | Eventually unlocks scheduled posting and proper analytics API |
| Operator spending > 15 min/day on Notion bookkeeping | Wire `render.sh` → Notion API auto-create rows | Closes the loop |
| Channel earns first $100 (newsletter / affiliate / sponsorship) | Buffer Essentials $5/channel for actual scheduled posting | Now the time-saving justifies the cost |
| You take a vacation | Flip `LLM_MODE=api` env var → cron uses paid Anthropic API | Falls back automatically while you're offline |
| Voice cloning becomes a brand priority | ElevenLabs Pro $22/mo, swap Kokoro out | Brand-voice consistency at the audio layer |
| 5+ posts/day cadence | Remotion Lambda for cloud rendering | Local Mac becomes the bottleneck |

---

## Master task list — all phases at a glance

Copy this into Notion or wherever you track tasks. **Bold = critical path.**

| ID | Phase | Layer | Task | Effort | Status |
|---|---|---|---|---|---|
| P0.1 | 0 | All | **Pick handle, voice, niche, cadence (decisions.md)** | 1h | ☐ |
| P0.2 | 0 | 1 | Manual: pick 1 source, save screenshot | 30m | ☐ |
| P0.3 | 0 | 3 | Manual: draft script via Claude Code (no slash command yet) | 15m | ☐ |
| P0.4 | 0 | 4 | Manual: assemble in CapCut on phone | 60m | ☐ |
| P0.5 | 0 | 5 | Manual: pick CapCut royalty-free track | 5m | ☐ |
| P0.6 | 0 | 6 | **Post to IG + YT, track 7-day analytics manually** | 15m + 14m | ☐ |
| P1.1 | 1 | All | Set up channel folder + git init | 15m | ☐ |
| P1.2 | 1 | 3 | Write voice.md (1 page) | 30m | ☐ |
| P1.3 | 1 | 3 | Save first 2 posts as few-shot examples | 20m | ☐ |
| P1.4 | 1 | 1 | Bookmark "morning rounds" 5 sources | 30m | ☐ |
| P1.5 | 1 | 3 | **Author /draft-from-url slash command** | 45m | ☐ |
| P1.6 | 1 | 4 | Build CapCut template | 90m | ☐ |
| P1.7 | 1 | 5 | Curate 5 Pixabay Music tracks + license.json | 30m | ☐ |
| P1.8 | 1 | 6 | Create Notion Posts Queue DB | 30m | ☐ |
| P1.9 | 1 | 6 | **Run 5-post sprint, write retrospective** | 5×30m + 30m | ☐ |
| P2.1 | 2 | 4 | Install Remotion, render hello world | 30m | ☐ |
| P2.2 | 2 | 4 | **Build Reel composition template** | 4h | ☐ |
| P2.3 | 2 | 4 | Install Kokoro, integrate into render | 1h | ☐ |
| P2.4 | 2 | 4 | Install faster-whisper, integrate captions | 1h | ☐ |
| P2.5 | 2 | 4 | **Write render.sh wrapping all of above** | 45m | ☐ |
| P2.6 | 2 | 5 | Add mood field to draft schema | 15m | ☐ |
| P2.7 | 2 | 5 | ffmpeg music ducking in render.sh | 30m | ☐ |
| P2.8 | 2 | 5 | Grow music library to 15 tracks | 30m | ☐ |
| P2.9 | 2 | 6 | Sync render output to Dropbox/iCloud | 15m | ☐ |
| P3.1 | 3 | 1 | Daily 3-source Python pull script (Reddit + arXiv + HF) | 30m | ☐ |
| P3.2 | 3 | 2 | **Author /rank-today slash command** | 1h | ☐ |
| P3.3 | 3 | 2 | Add posted-history dedup to ranker | 30m | ☐ |
| P3.4 | 3 | 3 | **Author /draft-top-3 slash command** | 45m | ☐ |
| P3.5 | 3 | 3 | Author /judge-drafts slash command | 30m | ☐ |
| P3.6 | 3 | 4 | Author /assemble-queue slash command | 30m | ☐ |
| P3.7 | 3 | 6 | Author /post-checklist slash command | 30m | ☐ |
| P4.1 | 4 | 1 | Provision Hetzner VPS | 30m | ☐ |
| P4.2 | 4 | 1 | Install Docker + Compose | 15m | ☐ |
| P4.3 | 4 | 1 | **Deploy RSSHub via Docker Compose** | 2h | ☐ |
| P4.4 | 4 | 1 | feeds.yaml + cron pull script (20 X + 5 NL + arXiv) | 3h | ☐ |
| P4.5 | 4 | 1 | rclone/git sync raw data to Mac | 30m | ☐ |
| P4.6 | 4 | 2 | MiniLM embedding dedup | 1h | ☐ |
| P5.x | 5 | varies | Optional automation — see triggers above | — | ☐ |

**Critical path total:** ~25–30 hours of focused work spread over 6 weeks. ~1 weekend per phase.

---

## Time budget by week

| Week | Focus | Build hours | Posting hours | Total |
|---|---|---|---|---|
| 1 | Phase 0 + start Phase 1 (5 manual posts, voice doc, slash command) | 4–6 | 2–3 | 6–9 |
| 2 | Finish Phase 1, start Phase 2 (Remotion + Kokoro install) | 4–5 | 2–3 | 6–8 |
| 3 | Phase 2 — render.sh ships | 4–6 | 1.5 | 5.5–7.5 |
| 4 | Phase 3 — slash commands + ranker | 3–4 | 1.5 | 4.5–5.5 |
| 5 | Phase 3 hardening + start retrospectives | 1–2 | 1.5 | 2.5–3.5 |
| 6+ | Phase 4 only if Phase 3 ritual feels stable | 4–6 (one weekend) | 1 | 5–7 |

After week 6: ~1 hour/day total. Most of that is the morning ritual + posting.

---

## What this plan changes vs. `execution-plan.md`

The original `execution-plan.md` is structured **by week (90-day calendar)** with all six layers built mostly in parallel during weeks 3–6. That's a good plan if you're confident about the format.

**This plan flips the order:** *post-first, infra-last*. Specifically:
1. **Phase 0** (Day 1–2) — first post end-to-end manual, no code committed.
2. **Layer 4 (Asset Assembly)** is automated **before** Layer 1 (Ingestion). The reverse of intuition, but: Layer 4 is the slowest manual step (~20 min/post in CapCut), and Layer 1 manual is cheap (~5 min/day for 3 sources).
3. **Layer 1 (Ingestion / RSSHub)** is automated **last**, because manual sourcing is the cheapest manual step and yak-shaving Docker on a VPS in week 1 is a recipe for not shipping anything.

If you're building this and a step takes 2× longer than the estimate, **go back to manual for that step** and re-attempt automation later. The pipeline working at 80% reliability with manual gap-filling is far better than 100% pipeline reliability you don't have.

---

## Open questions / decisions still owed

1. **Niche slice for Phase 0** — pick one of: model releases / tool launches / research papers / company news. Default: model releases (highest signal, easiest to screenshot, broadest audience).
2. **First-post format** — single-screenshot voiceover Reel, or 3-image carousel? Default: single-screenshot Reel (one variable to test).
3. **Posting time** — default: 9 AM IST (high IG/YT engagement window per generic guidance, UNVERIFIED for IN AI audience specifically). Test 1 morning + 1 evening slot in week 1.
4. **Whether to use your own face on first post** — none of the plan requires it. Faceless = lower friction, but losing the human element costs follow-rate per recent IG algo signals (UNVERIFIED for the AI niche specifically). Defer this until after 5 posts.

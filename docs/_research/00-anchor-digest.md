# Anchor Digest — AI News Shorts Project

**Source:** `/Users/mnuqwe/Desktop/workspace-hub/personal/ai-news-short-form-automation-2026-06-06.md`
**Digest date:** 2026-06-06
**Purpose:** Ground-truth summary for downstream layer-deep-dive agents. All section refs map to the anchor research.

---

## Verified ingestion sources

Source: anchor §1.2 "Concrete free sources verified to be programmatically ingestible" + §1.1 RSSHub + §1.2 X handles list.

| Source | Endpoint / Route | Auth | Cadence | Verified? | Risk |
|---|---|---|---|---|---|
| **arXiv cs.AI** | `https://rss.arxiv.org/rss/cs.AI` (also `/atom/cs.AI`) | None | Daily, midnight ET, skips weekends | **VERIFIED** — live HTTP 200, parseable RSS 2.0 (claim #2) | Low |
| **Hugging Face Daily Papers** | `https://huggingface.co/papers` (Daily/Weekly/Monthly views, curated by AK / @akhaliq) | None | Daily | **VERIFIED** direct page (claim #1). No native RSS — must scrape. | Low |
| **r/LocalLLaMA** (and r/singularity, r/MachineLearning, r/OpenAI, r/ArtificialIntelligence, r/StableDiffusion) | `https://www.reddit.com/r/<sub>/.rss` → Atom XML | None | Continuous | **VERIFIED** for r/LocalLLaMA via curl (claim #5); pattern verified for others | ~100 req/IP rate-limit window |
| **TLDR AI** | `https://tldr.tech/ai` (newsletter inbox parse) | Email signup | Daily | **VERIFIED** direct page + media kit (claims #3, #4); ~920K–1.1M readers | Inbox-parse pipeline required |
| **The Rundown AI** | `https://www.therundown.ai/` (newsletter inbox parse) | Email signup | Daily | **VERIFIED** direct page (claim #6) | Inbox-parse pipeline required |
| **RSSHub backbone** | Self-hosted Docker, route-based HTTP, e.g. `http://rsshub:1200/twitter/user/<handle>` | None (self-host) | Real-time on poll | Open-source AGPL/MIT (claim #0). "5,000 instances / world's largest" framing is **self-reported** | Twitter routes break monthly when X changes anti-scraping defenses |
| **X / Twitter handles** (UNVERIFIED list) — Labs: @OpenAI, @AnthropicAI, @GoogleDeepMind, @MetaAI, @MistralAI, @xai, @huggingface; People: @sama, @karpathy, @ylecun, @demishassabis, @gdb, @ilyasut; Aggregators: @nickadetc, @minchoi, @rowancheung, @_akhaliq | Via RSSHub `/twitter/user/{handle}` OR paid Twitter API v2 ($100/mo Basic, $5K/mo Pro) OR Apify/ScrapFly | Varies | High-frequency | **UNVERIFIED** — list seeded from research question. RSSHub route reliability is the operational risk. | High — assume monthly maintenance toil |
| **Other newsletter feeds** — Ben's Bites, Last Week in AI, AI Breakfast, Superhuman, The Neuron, Import AI | `{newsletter}.substack.com/feed` or `/rss` | None | Daily/weekly | **UNVERIFIED** — standard Substack/Beehiiv pattern; verify each individually | Low |

---

## Legal / policy constraints (the binding architecture rails)

Source: anchor §3 "Legal & Policy Risk".

1. **YouTube Inauthentic Content policy (effective July 15, 2025)** — VERIFIED, primary source `support.google.com/youtube/answer/1311392`. Three operative sub-rules that directly hit the user's proposed format:
   - **Reused content rule (claim #9):** Repurposed content needs "significant original commentary, substantive modifications, or educational/entertainment value." Operative test: *"viewers can tell that there's a meaningful difference between the original video and your video."*
   - **AI-template rule (claim #10):** Prohibits "AI-generated content made with generic templates giving the impression of mass production without adding the creator's original, authentic insights or perspective." Restricts monetization (YPP), not necessarily removal.
   - **Social-media compilation rule (claim #11):** Verbatim — "Short videos you compiled from other social media websites" are not allowed for monetization, *even with permission from the original creator*.
   - **Architectural implication:** every published video must contain original commentary (voice or on-screen text) that produces a "meaningful difference." Pure tweet-screenshot+music = ineligible for YPP.

2. **Instagram originality demotion** — UNVERIFIED (vendor-claim sourced). 2024 originality updates demote unoriginal Reels in distribution. Mitigation identical to YT: original framing, original on-screen text, original voice/talking-head layer.

3. **X / Twitter screenshot legal status** — UNVERIFIED (secondary research). X dev terms historically restrict bulk display in alt interfaces; screenshots for commentary/news are widely practiced and rarely DMCA'd. Fair use favors transformative commentary. Mitigations: (a) credit OP on-screen, (b) add original commentary, (c) don't monetize bare screenshot, (d) honor takedowns immediately.

4. **Music licensing** — UNVERIFIED in detail. IG/YT built-in libraries are licensed for personal/creator use; IG Business library is more limited; YT Shorts library generally usable for monetized Shorts. Safe choices for a commercial channel: **Epidemic Sound (~$15/mo), Artlist (~$15/mo), Uppbeat (free + paid), YT Audio Library (free)**. Never copyrighted music — Content ID will mute or claim revenue.

---

## Posting API limits (manual posting today; useful for future scale)

Source: anchor §4.1, §4.2.

### Instagram Graph API (VERIFIED — claims #12-#14)
- Daily rate limit: **100 API-published posts per 24-hour rolling window**; carousels count as 1 post.
- **Internal inconsistency caveat (claim #12):** anchor noted carousel sub-section quotes "50 posts / 24h" — UNVERIFIED whether this applies to carousel-heavy patterns specifically; headline rate-limit is 100.
- Supported media: single image/video, **Reels** (`media_type=REELS`), **Stories** (`media_type=STORIES`), **Carousels** (up to 10 mixed images/videos).
- Account requirement: **Instagram Business or Creator** (professional account).
- OAuth — Instagram Login path: `instagram_business_basic` + `instagram_business_content_publish`.
- OAuth — Facebook Login path: `instagram_basic` + `instagram_content_publish` + `pages_read_engagement`.
- 2-step publish flow: `POST /{ig-user-id}/media` → poll `status_code=FINISHED` → `POST /{ig-user-id}/media_publish`.

### YouTube Data API (VERIFIED — claims #15-#17)
- Endpoint: `videos.insert` — costs **1 quota unit** per call; default daily cap **100 calls/day**.
- OAuth scopes (any one): `youtube.upload`, `youtube`, `youtubepartner`, `youtube.force-ssl`.
- **Critical gotcha (claim #17):** projects created after **28 July 2020** that are unverified can only upload **private** videos until they pass the YouTube API compliance audit. **Apply for the audit on day 1**, not after launch.

### Third-party schedulers (VERIFIED pricing — claims #18-#21)
- **Buffer Essentials:** $5/channel/mo ($60/yr). IG Reels + YT Shorts auto-publish supported. IG personal accounts get notification-only. Unlimited scheduled posts/channel (5K fair-use cap).
- **Postiz:** AGPL-3.0 OSS, 30+ networks. SaaS tiers: Standard $29 (5 ch / 400 posts/mo / 2 webhooks) → Team $39 (10 ch / unlimited / **RSS auto-posting unlocked** / 10 webhooks) → Pro $49 (30 ch) → Ultimate $99 (100 ch). **Self-hosted = $0** + ~$5–10/mo VPS via `gitroomhq/postiz-app` Docker.
- UNVERIFIED: Later, Metricool, Hootsuite, ContentStudio, Publer, SocialBee — vendor claims support IG Reels + YT Shorts, parity not verified.

---

## Monetization playbook (Rundown AI model)

Source: anchor §6.1, claim #7 (high confidence, directly observed on therundown.ai).

**Audience-first, then four non-RPM revenue streams** — all visible on the Rundown site today:
1. **Direct advertising** (`/advertise-with-us`).
2. **Paid education** — AI University (`/ai-university`), Certificates (`/certificates`), Workshops (`/workshops`).
3. **AI Job Board** (`jobs.therundown.ai`).
4. **Sponsored / branded enterprise content** — Cloudera, UiPath, Cisco, Microsoft, Dropbox, Meta, OpenAI exclusives.

**Anchor verdict:** *"Newsletter or short-form content is the audience-building front door; revenue comes from ads, courses, jobs, and sponsorships built on top."* YT Shorts RPM ($0.03–0.08 / 1K views, UNVERIFIED) is rounding error vs. a single $2K newsletter sponsorship at 10K subs.

**Funnel implication for this project:** every IG/YT post should drive to a newsletter capture (link in bio → Beehiiv) by ~day 60. That newsletter is the monetization vehicle, not the videos.

UNVERIFIED time-to-10K benchmarks: YT 60–120 days with daily posting + viral format; IG 90–180 days due to originality demotion.

---

## Prior 3-tier stack snapshots

Source: anchor §7.1 + §5.3 cost table. **Note:** anchor's "fully-automated" tier prices at ~$170/mo (not $200/mo as paraphrased in the task brief) — using anchor numbers verbatim.

### Budget tier — ~$26/mo
For: solo creator validating the format.
- $5 VPS (DigitalOcean / Hetzner) running RSSHub + n8n + Postgres
- Supabase free tier
- Claude Haiku for ranking + drafting (~$1/mo at 90K tokens)
- Buffer Essentials, 3 channels (IG + YT + X) = $15
- Uppbeat free music
- ElevenLabs Starter $5
- Bannerbear free tier OR self-hosted Remotion
- n8n self-hosted on the same VPS

### Mid tier — ~$95/mo
For: creator at 1K-5K followers ready to scale to 3 platforms.
- Budget tier baseline +
- Bannerbear paid ($49)
- Epidemic Sound ($15)
- ElevenLabs Starter ($5)

### Fully-automated tier — ~$170/mo
For: channel at 10K+ wanting 5+ posts/day across 5+ accounts.
- Postiz Team self-hosted ($0 + ~$10 infra)
- Dedicated Claude Sonnet ranker
- Remotion render farm
- ElevenLabs Creator ($22)
- Epidemic Sound ($15)
- Bannerbear Pro ($99)

**Cost-aware note for this project (solo, manual posting):** since user is hand-posting, scheduler costs (Buffer $15 / Postiz $29) drop out — replace with a free local "queue folder + caption draft" sink. That makes the practical Budget tier closer to **$11/mo** (VPS + LLM + ElevenLabs); Mid roughly **$80/mo** with Bannerbear+Epidemic+ElevenLabs.

---

## Top risks

Source: anchor §7.4 risk register. Ranked by combined likelihood × impact.

1. **YT Inauthentic Content demonetization** — High likelihood if pure-screenshot format used; total YPP loss. *Mitigation: mandatory original commentary / voiceover / on-screen analysis on every post; never compile multiple tweets without original framing.* (Claims #8-#11.)
2. **RSSHub Twitter route breakage** — High likelihood on every X anti-scraping update; loss of X ingestion. *Mitigation: maintain 2-3 backup ingestion paths (paid Twitter API tier, Apify/ScrapFly scrapers); accept monthly maintenance.*
3. **IG distribution demotion** for unoriginal content — Medium-high; Reels stop reaching new audiences. *Mitigation: same as #1.*
4. **YT API audit denied / delayed** — Medium; uploads stuck private. *Mitigation: apply day 1; manual upload fallback for first 30 days.* (Claim #17.)
5. **Music Content ID claim** — Medium; revenue diversion. *Mitigation: only Uppbeat / Epidemic Sound / YT Audio Library on monetized channels; re-check commercial-use clauses.*
6. **DMCA / takedown on tweet screenshots** — Low; per-post removal. *Mitigation: credit source; honor takedowns; never monetize bare screenshot.*
7. **IG account suspension** for ToS automation — Low if using Graph API. *Mitigation: only Buffer / Postiz / Graph API, no mobile-app emulators; stay <100 posts/24h.*

---

## Verified tool capabilities (vs. UNVERIFIED)

| Tool / Claim | Status | Evidence |
|---|---|---|
| RSSHub open-source, route-based, Docker self-host | **VERIFIED** | github.com/DIYgod/RSSHub (claim #0) |
| RSSHub "5,000 instances, world's largest" framing | UNVERIFIED (self-reported) | RSSHub README |
| arXiv RSS 2.0 at `/rss/{category}` | **VERIFIED** | Live HTTP 200 + info.arxiv.org/help/rss.html (claim #2) |
| HF Daily Papers structure (Daily/Weekly/Monthly) | **VERIFIED** | huggingface.co/papers direct (claim #1) |
| Reddit `.rss` returns Atom, no auth | **VERIFIED** | Live curl r/LocalLLaMA (claim #5) |
| TLDR AI 5-min daily format + ~920K-1.1M readers | **VERIFIED** | tldr.tech/ai + media kit (claims #3, #4) |
| Rundown AI "Learn AI in 5 min/day" + 4-stream monetization | **VERIFIED** | therundown.ai (claims #6, #7) |
| YT "Inauthentic Content" policy (Jul 15 2025) — all 3 sub-rules | **VERIFIED** | support.google.com/youtube/answer/1311392 (claims #8-#11) |
| IG Graph API: 100 posts/24h, Reels/Stories/Carousels supported, Business/Creator only, OAuth scopes | **VERIFIED** (carousel sub-section "50 posts" caveat noted) | developers.facebook.com/docs/instagram-platform/content-publishing (claims #12-#14) |
| YT `videos.insert` 1 unit / 100 calls/day, OAuth scopes, post-2020 unverified=private | **VERIFIED** | developers.google.com/youtube/v3/docs/videos/insert (claims #15-#17) |
| Buffer Essentials $5/channel/mo, IG/YT auto-publish | **VERIFIED** | buffer.com/pricing (claims #18, #19) |
| Postiz AGPL-3.0, 30+ networks, full pricing tiers | **VERIFIED** | postiz.com + github.com/gitroomhq/postiz-app (claims #20, #21) |
| X handle list (@sama, @karpathy, @OpenAI, etc.) | **UNVERIFIED** | Compiled from research-question seed |
| X screenshot fair-use / DMCA practice | **UNVERIFIED** | Secondary research only |
| IG originality demotion (2024 update) | **UNVERIFIED** | Vendor-claim sourced |
| Music licensing details (IG vs YT libraries) | **UNVERIFIED** in detail | General guidance |
| Other newsletter feeds (Ben's Bites, Last Week in AI, etc.) | **UNVERIFIED** | Standard pattern, verify each |
| Other schedulers (Later, Metricool, Hootsuite, ContentStudio, Publer, SocialBee) | **UNVERIFIED** | Vendor claims |
| Twitter API paid tier prices ($100 Basic / $5K Pro) | UNVERIFIED in this pass | Widely cited |
| AI-tech YT long-form CPM $8-25; Shorts RPM $0.03-0.08 | **UNVERIFIED** | Industry estimates |
| Time-to-10K-followers 60-120d (YT) / 90-180d (IG) | **UNVERIFIED** | Industry hearsay |

---

## Open questions surfaced by the research

1. **What "meaningful difference" actually clears YPP review in 2026?** Anchor establishes the rule but doesn't quantify. Downstream agent should test: is 2-3 sentences of ElevenLabs narration enough, or is a talking-head layer required?
2. **Is the IG carousel "50 posts/24h" sub-limit real or a doc artifact?** (Anchor flagged the inconsistency vs. the 100-post headline rate.)
3. **Which X ingestion path is most durable in 2026?** RSSHub vs. paid Twitter API vs. Apify vs. ScrapFly — anchor doesn't pick, but flags RSSHub Twitter routes as high-maintenance.
4. **Is HF Daily Papers scrapable cleanly without a hidden API?** Anchor says "scrape, no native RSS" but doesn't specify selectors / rate limits.
5. **TLDR AI / Rundown AI inbox-parse pipeline:** what's the canonical implementation? IMAP + LLM extraction? Forwarding rule + webhook? Anchor names them as sources but doesn't engineer the parse.
6. **Voiceover quality bar for IG / YT in 2026:** ElevenLabs Starter ($5) sufficient, or does the anti-AI-template rule (claim #10) require human-recorded narration?
7. **Which screenshot tool / API is sanctioned for tweet capture?** Anchor mentions Playwright; downstream needs to confirm reliability and check whether render fidelity matches what audiences recognize.
8. **Carousel vs. Reel vs. Short — which format index ranks highest** for AI-news content in 2026? Anchor recommends "Carousel-first on IG + text-on-screen Shorts on YT" but doesn't cite engagement data.
9. **Newsletter capture choice:** Beehiiv mentioned as bio-link target; Substack / Kit / ConvertKit not compared. Cost-aware choice TBD.
10. **Queue / draft sink for manual posting:** Notion vs. Airtable vs. local folder vs. self-hosted. Cost-aware solo-operator choice TBD — anchor focuses on auto-post path.

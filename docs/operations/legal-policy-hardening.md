# Legal & Policy Hardening Playbook

> Layer: operations / legal-policy | Project: ai-news-shorts | Last updated: 2026-06-06
> Owner: solo operator (manual posting). Pipeline ends at "publish-ready MP4 + caption draft" in a queue folder.
> Anchor source: `/Users/mnuqwe/Desktop/workspace-hub/personal/ai-news-short-form-automation-2026-06-06.md` (claims #8-#11 verified against `support.google.com/youtube/answer/1311392`).

---

## 0. Why this layer exists

This pipeline ingests third-party material (X posts from genuine AI sources), reformats it, layers music, and republishes to platforms (IG Reels, YT Shorts) that have explicit, *active* policies against thinly-transformed reposts. The anchor research established two binding constraints:

1. YouTube's **Inauthentic Content** policy (effective 2025-07-15) makes the bare "screenshot + music" format **YPP-ineligible** (claims #8-#11; primary source: `support.google.com/youtube/answer/1311392`).
2. Instagram's 2024 originality update demotes unoriginal Reels in distribution (UNVERIFIED — vendor-claim sourced; mitigation is identical to YT).

So legal/policy hardening is not a paperwork exercise — it is *what makes the channel viable*. Every artifact this pipeline produces must satisfy a checklist before it leaves the queue. This document is that checklist plus the supporting reasoning.

---

## 1. Per-platform policy summary (concise table)

| Platform / Domain | Operative rule (2026) | Source | Verified? | Practical implication for this pipeline |
|---|---|---|---|---|
| **YouTube — Inauthentic Content (Reused)** | "Repurpose[d] content...without adding significant original commentary, substantive modifications, or educational or entertainment value." Operative test: *"viewers can tell that there's a meaningful difference between the original video and your video."* | `support.google.com/youtube/answer/1311392` | VERIFIED (claim #9) | Mandatory voiceover or on-screen original commentary on every Short. |
| **YouTube — AI-template rule** | Bans "AI-generated content made with generic templates giving the impression of mass production without adding the creator's original, authentic insights or perspective." | same | VERIFIED (claim #10) | Custom Remotion composition (not Submagic/Captions.ai default templates). Original analysis bullets per post — not boilerplate. |
| **YouTube — Social-media compilation rule** | "Short videos you compiled from other social media websites are not allowed for monetization." Applies *even if you have permission from the original creator*. | same | VERIFIED (claim #11) | One source per Short is OK with framing; *never* compile multiple tweets without strong original through-line. |
| **YouTube — API audit gotcha** | Projects created after 28 Jul 2020 upload **private only** until compliance audit passes. | `developers.google.com/youtube/v3/docs/videos/insert` | VERIFIED (claim #17) | N/A for manual posting today, but if you ever automate uploads — apply day 1. |
| **Instagram — originality demotion** | 2024 originality update demotes unoriginal Reels in feed/Reels distribution. | Meta blog / vendor reporting | UNVERIFIED | Same mitigations as YT — original framing, narration, on-screen commentary. |
| **Instagram — automation ToS** | Only the official Graph API (Business/Creator account) is sanctioned. Mobile-app emulators (Jarvee etc.) are explicitly prohibited. | `developers.facebook.com/docs/instagram-platform/content-publishing` | VERIFIED (claims #12-#14) | Manual posting from your own phone is, of course, fine; never run shadow-grow tools on the same account. |
| **X / Twitter — screenshot use** | X Developer Agreement & Policy restricts bulk display of tweets in alternative interfaces; screenshots for **commentary/news** are widely practiced and rarely DMCA'd. Fair use favors transformative commentary. | `developer.twitter.com/en/developer-terms`, `help.x.com/en/rules-and-policies` | UNVERIFIED in detail (anchor §3.2) | Always credit OP on-screen, add original commentary, never claim as own, honor takedowns immediately. |
| **X — copyright (DMCA)** | X processes DMCA takedowns on republished content. Republishing a tweet whose original was deleted is the highest-risk move. | `help.x.com/en/rules-and-policies/copyright-policy` | UNVERIFIED in pass | Never publish a screenshot of a tweet that has been deleted from X — re-validate URL right before render. |
| **Music — copyright** | Content ID matches commercial recordings; even partial matches mute or claim revenue on YT. IG's Reels music library is region-limited and **more restricted on Business/Creator accounts**. | `support.google.com/youtube/answer/2797466`; Meta licensing pages | UNVERIFIED in detail | Use only Uppbeat / YT Audio Library / Epidemic Sound / Artlist on the channel. Never use IG's in-app library on a Business account without re-checking commercial-use clauses. |

---

## 2. Pre-publish compliance checklist (every post must pass all 9)

Run this manually before uploading from the queue folder. Each post's `metadata.json` (produced by the Asset Assembly layer) should track the answer to each. If any checkbox is "no," do not publish.

1. **Original commentary present:** Voiceover ≥10 seconds OR on-screen "Why this matters" card with ≥3 distinct original bullets. Not a paraphrase of the source — your *interpretation*. (YT claim #9.)
2. **Custom composition, not generic AI template:** Rendered from your own Remotion composition (or equivalent) — *not* a stock Submagic/Captions.ai/Pictory template. (YT claim #10.)
3. **Single source per Short / Reel:** Or, if multiple, a clear original through-line that ties them ("Three labs reacted to X — here's what each missed"). Never a bare 5-tweet compilation. (YT claim #11.)
4. **Source attribution on-screen:** Original poster handle visible during the screenshot section ("Source: @sama"). Permalink in caption.
5. **Source URL still live:** HEAD-check the source tweet URL ≤5 minutes before publish. If 404 / deleted, do not publish — drop the item. (DMCA risk.)
6. **Music is from a verified-clear library:** Uppbeat / YT Audio Library / Epidemic Sound / Artlist. The track ID is logged in `metadata.json`. *No* in-app IG music on Business accounts without re-checking license; *no* ripped audio.
7. **No watermark removal:** The source X post screenshot retains its original handle/timestamp. You may *crop* whitespace; you may not erase the X logo or username.
8. **Caption drafted with disclosure where applicable:** If the voiceover is AI-generated (ElevenLabs), the caption includes a discreet "(AI-narrated)" tag. Optional today, defensive for future policy drift.
9. **Loudness normalised:** -14 LUFS integrated, ≤ -1.5 dBTP. (Asset Assembly layer enforces; verify on QA pass.)

A 10th, opt-in checkbox for higher-risk posts (e.g., screenshot of a controversial tweet from a public figure):

10. **No-defamation pass:** The original tweet is presented in context, not edited or quoted in a way that misrepresents the speaker. Your commentary attacks the *idea*, not the person.

---

## 3. Original commentary requirement deep-dive

**What YouTube literally says** (from `support.google.com/youtube/answer/1311392`, claims #9-#11): you must add "significant original commentary, substantive modifications, or educational or entertainment value" such that "viewers can tell that there's a meaningful difference between the original video and your video."

YouTube does not publish a word count, a duration target, or a "tone" rubric. The bar is enforced subjectively by YPP reviewers and ML signals. From scattered creator reports (UNVERIFIED, secondary), the operative pattern that survives review is:

- **≥10 seconds of original-content audio** (voiceover or face-cam) per Short — i.e., for a 35s Short, roughly a third of runtime carries your analysis, not the source.
- **An interpretive frame**, not a recap. Reviewers can tell the difference between "Sam Altman tweeted that GPT-5 is coming" (recap, fails) and "Altman's claim is the third time OpenAI has hinted at this in 90 days — here's why this one is different" (interpretation, passes).
- **Substantive modification of the source material's structure**: you don't show the tweet as the *whole* video; the tweet is one beat in a 4-beat structure (hook → source → interpretation → CTA).

### Compliant commentary lines (pattern: claim → context → why-it-matters)

> "Anthropic just shipped Opus 4.7 with a 1M context window. That's 5× what they had two months ago. The interesting part isn't the size — it's that they shipped it without raising prices. That's a signal they think Opus is sticky enough to lose margin on."

> "Three labs released sub-7B models this week. The one nobody is talking about is Mistral's, because it's the only one that runs on a phone. If you're building local AI products, today's the day the spec sheet stopped mattering and distribution started."

> "OpenAI's job listing for 'GPT-6 evals' leaked. Two things to notice — first, the role is in London, not SF. Second, the JD specifically mentions 'long-horizon agent tasks.' That's the next axis of competition, not parameter count."

Each is ~50 words, ~15 seconds of speech, and contains: *the news item* + *your context window* + *what to do with it*. That's the formula.

### Non-compliant commentary lines (will fail YPP review)

> "Wow, OpenAI just released GPT-5! This is huge!! Follow for more AI news!!" — pure reaction, no interpretation. Also reads as bot.

> "Sam Altman tweeted: '[full quoted tweet]'. Crazy times we're in." — re-narration of source + filler. The "modification" is below the meaningful-difference bar.

> "Top 5 AI launches this week: 1. ... 2. ... [reads each tweet verbatim]" — compilation rule (claim #11) trigger; even with permission this fails monetization.

> "AI is changing everything. Here's a tweet about it." — generic AI-template tone (claim #10) trigger.

### Tone & subject-matter framing rules

- **Tone:** analytical, not breathless. Avoid "this changes everything," "huge news," exclamation stacks. Reviewers and ML signals correlate hyperbole with low-quality content.
- **Subject-matter framing:** treat the tweet as evidence, not as the subject. The subject is the *trend* the tweet exemplifies.
- **Word-count target:** 40-70 words per 30s Short body (the "body" array in `script.json`); 80-120 for 60s. Voiceover script should read in 18-30s respectively to leave room for hook + CTA.

---

## 4. X screenshot strategy

### Recommended pattern

- **Capture:** Playwright headless screenshot of the live tweet permalink (Asset Assembly layer §6 in `04-asset-assembly.md`). Preserve the X UI chrome (handle, blue-check if present, timestamp, like/retweet counts at point-of-capture). This is the *authenticity signal* — viewers recognize a real X UI and instinctively trust it more than a re-rendered card.
- **Attribution overlay:** in the Remotion composition, render a "Source: @handle · YYYY-MM-DD" caption directly under or beside the screenshot for the entire duration the screenshot is on screen. The Asset Assembly composition already has this in the `<ScreenshotPanZoom>` component (`source layer 04`).
- **Caption:** include the canonical permalink in the IG caption / YT description. (`https://x.com/<handle>/status/<id>`.)
- **Preservation:** archive the screenshot + a `source_meta.json` (handle, captured_at, original tweet text) in `archive/{date}/{slug}/` for ≥90 days for forensic re-construction if a takedown lands.

### Things to avoid (each is a real risk vector)

| Avoid | Why | Mitigation |
|---|---|---|
| Removing the X watermark / handle / timestamp | Looks like trying to hide the source — defeats fair-use commentary defense and risks DMCA. | Never crop those out. Crop only whitespace. |
| Claiming the screenshotted post as your own | Misrepresentation; can trigger platform reports. | Always lead with "Sam Altman just posted..." not "Just learned that..." |
| Posting a screenshot of a tweet that has since been deleted | The OP wanted it gone; republishing is the strongest DMCA case against you, plus it's a bad-faith move. | URL HEAD check ≤5 min before publish (Asset Assembly failure-mode table covers this). |
| Bulk compilations (5+ tweets in one Short) | Hits YT compilation rule (claim #11) directly; also fails fair-use because it's not transformative *enough*. | Single-tweet-per-Short with original analysis. |
| Editing tweet content (faking a quote) | Defamation territory. Severe legal risk far beyond ToS. | Only show real, unedited screenshots. If you need to make a point about hypothetical tweets, render a *labeled* mock-up. |
| Screenshotting protected (private) accounts | Bypasses access controls; severe ToS violation. | Public posts only. |

### Custom-styled tweet-like cards (not screenshots) — pros / cons

This is the Asset Assembly "Path B" fallback: instead of a real screenshot, render a `<TweetCard>` React component inside Remotion using the source metadata.

**Pros:**
- Never breaks (no scraping fragility).
- No ToS gray area on bulk display.
- Stylistically consistent across all posts (designer-controlled).
- Bypasses X's anti-scraping defenses entirely.

**Cons:**
- Loses the authenticity signal — audience can tell it isn't a real screenshot, and "is this AI-faked?" becomes the first comment.
- More effort upfront to build a card that looks credible.
- If you ever stylize the card too liberally, you flirt with misrepresentation (the audience might think they're seeing a real tweet that doesn't exist).
- Some platforms' moderation ML treats stylized cards as "low-effort template content" — potentially policy-risky on YT (claim #10).

**Verdict:** primary path = real screenshots; fallback = React tweet card when X scrape breaks. A/B for two weeks (Asset Assembly open question #3).

---

## 5. Music licensing matrix

Goal: the music layered in every post must be cleared for *commercial use* on *both* IG and YT, on a *Business/Creator* account, *with* the in-video voiceover overlay (some libraries restrict this).

| Library | Cost | Commercial use on IG (Business) | Commercial use on YT (monetized) | Use with voiceover? | Verified? |
|---|---|---|---|---|---|
| **YT Audio Library** | $0 | OK (you're licensee on YT, but downloaded tracks can be reused — read each track's license) | OK on YT | Yes | UNVERIFIED in detail; primary source: studio.youtube.com Audio Library license per track |
| **Uppbeat (free tier)** | $0 (with credit) | OK | OK on YT | Yes | UNVERIFIED 2026 terms — verify at uppbeat.io/license |
| **Uppbeat Premium** | ~$7/mo | OK without credit | OK on YT | Yes | UNVERIFIED 2026 pricing |
| **Epidemic Sound Personal** | ~$15/mo | OK | OK on YT | Yes | UNVERIFIED 2026 pricing |
| **Artlist Personal** | ~$15/mo | OK | OK on YT | Yes | UNVERIFIED 2026 pricing |
| **IG in-app music library (Business account)** | $0 | Limited library; some tracks blocked for Business; varies by region | N/A (only inside IG) | Yes | UNVERIFIED — Meta documents the restricted library; recheck per track |
| **IG in-app music library (Creator/Personal)** | $0 | Larger library | N/A | Yes | UNVERIFIED |
| **Spotify / Apple Music / commercial recordings** | n/a | **NO** — Content ID claim, mute, account strike | **NO** — same | n/a | VERIFIED — Content ID is well-documented |
| **AI-generated music (Suno, Udio, etc.)** | $0-$10/mo | Gray area — depends on each tool's commercial-use clause. Suno Pro grants commercial use; free tier does not (UNVERIFIED 2026). | Same | Yes | UNVERIFIED — verify each tool's terms |

### Per-use-case rules of thumb

- **Voiceover-dominant Reel/Short (default for this pipeline):** Music bed at -8 to -10 dB below voiceover. Track from Uppbeat free tier is sufficient. Total cost: $0.
- **Music-driven montage (no voiceover):** Avoid; this is the policy-risky format. If you must, use Epidemic Sound or Artlist with paid plan, and add full-screen on-screen original commentary text to satisfy claim #9.
- **B-roll over voiceover (future tier):** Same as default; B-roll from Pexels/Pixabay (commercial-OK).

### Operational rule

The Music layer (`05-music-audio.md`) should pre-curate **3-5 tracks** tagged by mood (`tech-news`, `hype`, `calm-explainer`) from Uppbeat free tier. Each track's license PDF is saved alongside the audio file in `assets/music/{track-id}/license.pdf`. Track ID is written into every post's `metadata.json`. This is the audit trail if a Content ID claim ever lands — you can prove provenance in 30 seconds.

---

## 6. DMCA / takedown response plan

DMCA takedowns can land from three places: (a) the OP whose tweet you screenshotted, (b) a music rights-holder via Content ID, (c) a third party who claims defamation/misrepresentation (rare, more serious).

### Immediate response (first 30 minutes)

1. **Take the post down on the affected platform.** Do not contest reflexively; remove first. If the takedown is a YT Content ID claim that *muted* (not removed) the video, decide whether to leave-muted or delete.
2. **Pull the post from any sync sources.** If you cross-posted to X, also remove there. Update the queue folder's `metadata.json` to `status: "taken_down"`.
3. **Save the takedown notice.** Most platforms email a copy. Archive in `legal/takedowns/{date}-{slug}/`.

### Within 24 hours

4. **Forensic check:** does the post violate the compliance checklist (§2)? If yes, the takedown is correct — accept it, update process to prevent recurrence.
5. **Source check:** is the original tweet still live? If it was deleted between your capture and the takedown, the takedown is the OP's signal — never re-publish.
6. **Decide on counter-notice (only if the takedown is clearly wrong):** valid only when you have a fair-use defense. *On a personal AI-news commentary channel, fair use generally favors you when:* (i) you used a small portion (one tweet, not a thread), (ii) you added substantial original commentary, (iii) you didn't republish after deletion, (iv) you didn't profit from the bare screenshot. Even so — counter-notices invite litigation. Default = accept the takedown unless you're prepared to defend in court.

### Account-strike escalation

- **YT:** First copyright strike = warning + 90-day cooldown on monetization on the affected video; three strikes within 90 days = channel termination. (UNVERIFIED 2026 specifics — verify at `support.google.com/youtube/answer/2814000`.)
- **IG:** Repeated copyright issues lead to account restrictions; thresholds undocumented.
- **Mitigation:** if a strike lands, immediately review the prior 30 days of posts and proactively delete any with similar risk profile. Better to lose 5 posts than the channel.

### Music Content ID specific path (likely the most common takedown)

- YT will mute the audio or claim ad revenue automatically — no DMCA filed.
- Action: replace the music track with a different verified-clear track and re-upload as a new video. The original muted version stays up but earns nothing.
- Long-term: re-verify every track in `assets/music/` against YT Studio's audio claim test (drop a 30s test render in a private upload and check claim status before adding to the library).

### Defamation / misrepresentation claim (rare, serious)

- Stop the post immediately. Consult a lawyer before responding. The cost of a defamation suit dwarfs anything this channel earns at <100K followers.
- Mitigation in advance: never edit the screenshotted tweet text, never juxtapose a tweet with imagery/text that implies the OP said something they didn't, never use a tweet to attack the OP personally.

---

## 7. Account safety — ToS-safe automation patterns

The pipeline is automated *up to* the queue; final upload is manual. This dramatically reduces account-safety risk vs. automated posting. Still, the following patterns matter:

| Pattern | Why it matters | Recommendation |
|---|---|---|
| **Use only the manual / official IG/YT app for upload** | Sanctioned path; never triggers shadowban heuristics. | Default path for this project. Phone or browser. |
| **Don't run growth-bot / mobile-emulator tools** (Jarvee, follow/unfollow farms, comment bots) | Explicitly banned by IG ToS; instant shadowban or termination. | Never. |
| **Stay below human-plausible posting velocity** | IG's anti-spam ML flags accounts that post >10×/day from new accounts. | Cap at 3 posts/day for first 30 days; ramp to 5/day after. |
| **Don't repost the same exact MP4 across IG and YT in <30 minutes** | Cross-platform near-duplicate-hash detection (UNVERIFIED but reported). | Stagger uploads; produce a YT-specific cut (vertical aspect, slightly different captions). |
| **Don't use auto-DM or auto-reply tools** | Same family as growth bots — banned. | Reply manually. |
| **Use a real, verified Business/Creator account for IG** with 2FA | Hardens against takeover, and Business accounts have access to Insights you'll need anyway. | Convert account to Business early; enable 2FA. |
| **Avoid VPN/proxy hopping when uploading** | IG correlates new IPs/devices with takeover attempts; can trigger reverification loops. | Always upload from the same device(s) and home IP. |
| **Don't reuse copyrighted hashtags as if they're yours** (`#AppleEvent`, `#GoogleIO`) | Mild trademark gray area; not banned, but pointless. | Use generic AI hashtags. |
| **Maintain a single channel identity across IG and YT** | Some platforms cross-check for impersonation flags. | Same handle if available; same bio; same profile photo. |

### Backup-account hygiene (defensive)

Maintain a *secondary* IG account and a *secondary* YT channel from day 1 (different email, never log in from the same IP simultaneously). If the primary is restricted, the secondary becomes the bridge while you appeal. Per IG/YT ToS, multiple personal accounts are allowed; multiple Business accounts on the same Page are allowed. (UNVERIFIED 2026 — verify both ToS.)

---

## 8. Disclosure best practices

Disclosure is a low-cost, high-defensive-value habit. Even where not required today, it (a) signals good-faith to platforms during ML/human review, (b) future-proofs against the EU AI Act / FTC AI-content rules tightening in 2026-2027, (c) builds audience trust.

### When to add an "AI-assisted" / "Edited with AI" / "AI-narrated" tag

| Situation | Disclosure | Where to put it |
|---|---|---|
| Voiceover is ElevenLabs / Edge TTS / Coqui (any TTS) | "(AI-narrated)" | End of caption |
| Voiceover is your own real voice | None needed |  |
| Script was LLM-drafted but you edited and approved | Optional "(AI-assisted)" | End of caption |
| Visual elements include AI-generated images / video (Veo, Sora, Pika) | "Includes AI-generated visuals" | First line of caption + on-screen tag in last 2s |
| Tweet screenshot is real | None needed (it's *literally* a screenshot — the source is visible on-screen) |  |
| Tweet "screenshot" is actually a `<TweetCard>` React render | "Stylized recap of @handle's post — read original at [URL]" | First line of caption |

### Platform-specific labels

- **YouTube** has an "Altered or synthetic content" disclosure toggle in YT Studio for any video with AI-generated or significantly modified content (introduced 2024). UNVERIFIED 2026 specifics — verify at `support.google.com/youtube/answer/14328491`. Toggle it on for any video with TTS voiceover or AI-generated visuals. The label appears on the video page and is *low-cost* defensive disclosure.
- **Instagram / Meta** has an "AI info" tag that is auto-applied by Meta's classifiers when AI content is detected. You can also self-label. (UNVERIFIED 2026 specifics; primary source: Meta Transparency Center.)
- **X** has "Community Notes" (post-hoc) — you can't pre-disclose, but a transparent caption (`generated with…`) is good practice.

### What *not* to disclose

- Don't disclose the specific tools you use unless asked — operational security. ("AI-narrated" is enough; you don't need to specify "ElevenLabs voice 'Aria'.")
- Don't claim disclosure where you didn't actually use AI — false labels backfire.

### The 2-line disclosure footer template

For every caption, footer reads (when applicable):

```
Source: @handle · [permalink]
(AI-narrated · script reviewed by a human)
```

Two lines, ~20 characters each. Defensive, honest, audience-friendly.

---

## 9. Risk register (severity × likelihood × mitigation)

Severity 1-5 (5 = channel-termination level). Likelihood 1-5 (5 = will-happen-without-mitigation).

| # | Risk | Severity | Likelihood (without mitigation) | Likelihood (with mitigation) | Mitigation | Owner / Layer |
|---|---|---|---|---|---|---|
| 1 | YT marks Shorts as Inauthentic Content; loses YPP eligibility | 5 | 5 | 2 | Mandatory original commentary card + voiceover ≥10s on every post (§3); custom Remotion composition (not stock template); single-source-per-Short rule; Drafting layer rejects scripts with `body.length < 3` | Asset Assembly + Drafting + this layer |
| 2 | IG demotes Reels for unoriginality; reach collapses | 4 | 4 | 2 | Same as #1; original on-screen text per Reel; vary template variants weekly | Asset Assembly |
| 3 | DMCA takedown on a single post (OP request) | 3 | 2 | 2 | Always credit OP; never republish deleted tweets; URL HEAD check ≤5 min before publish; honor takedowns within 30 min (§6) | Pre-publish QA + this layer |
| 4 | Music Content ID claim (mute or revenue diversion) | 2 | 3 | 1 | Only Uppbeat / YT Audio Library / Epidemic Sound / Artlist; track ID logged in `metadata.json`; pre-test new tracks in a private YT upload | Music layer + Asset Assembly |
| 5 | YT copyright strike (3-strike termination risk) | 5 | 2 | 1 | Strict music library discipline; never use commercial recordings; takedown response plan (§6) | This layer |
| 6 | IG account suspension for ToS automation violation | 5 | 1 (manual posting) | 1 | Manual posting only; no growth bots; no mobile-app emulators (§7) | This layer |
| 7 | Defamation claim from a public figure | 5 | 1 | 1 | Never edit tweet text; commentary attacks ideas not people; no juxtaposition that implies false statements | Drafting + this layer |
| 8 | Tweet deleted between capture and publish (DMCA-amplified) | 3 | 3 | 1 | URL HEAD check ≤5 min before publish; archive screenshot but skip publish if 404 | Asset Assembly + this layer |
| 9 | RSSHub Twitter route breaks; pipeline starves | 3 | 4 | 2 | Backup ingestion paths (Apify burst, ScrapFly); accept monthly maintenance toil | Ingestion layer (§01) |
| 10 | EU AI Act / FTC AI disclosure rules tighten retroactively | 3 | 3 | 1 | Already disclose AI-narration today (§8); easy to expand labels if rules mandate | This layer |
| 11 | YT API audit denied (if ever automating uploads) | 4 | 3 | 1 | Manual posting today; if later automating, apply audit day 1 (claim #17) | Future posting layer |
| 12 | "AI template" classifier flags channel even with original commentary | 4 | 2 | 1 | Vary composition variants (3+ Remotion compositions on rotation); never reuse the same opening 2s frame structure; periodically rebuild the visual template | Asset Assembly |
| 13 | Voice-clone misuse claim (if cloning a real person's voice) | 5 | 1 (we're not cloning anyone) | 1 | Use only off-the-shelf TTS voices; never clone identifiable real voices, even your own without disclosure | Voice-Generation sub-step |
| 14 | Screenshot misrepresentation claim (faked quote) | 5 | 1 | 1 | Only screenshot real, unedited tweets; never composite tweet UI with custom text | Asset Assembly + this layer |
| 15 | Account takeover (phishing / credential leak) | 5 | 2 | 1 | 2FA on IG/YT/X; password manager; hardware-key for primary YT login; secondary recovery email locked to a different password | This layer |
| 16 | Cross-platform near-duplicate-hash flagging | 2 | 3 | 1 | Stagger uploads ≥30 min; produce platform-specific cuts | Pre-publish QA |
| 17 | Sponsored post comes in — FTC #ad disclosure missed | 3 | 2 | 1 | When monetizing via sponsorship, mandatory `#ad` or "Paid partnership" label (FTC + IG paid-partnership tag) | This layer (when relevant) |

**Top three to obsess over:** #1 (YT Inauthentic), #2 (IG demotion), #5 (YT copyright strike termination). Everything else is a paper cut by comparison.

---

## 10. Operating cadence — what to actually do, when

| Cadence | Action |
|---|---|
| **Per-post (every publish)** | Run §2 checklist; URL HEAD check; track music ID in `metadata.json`. |
| **Weekly** | Audit the 21 published posts for any policy drift (commentary too short? template repeating?). |
| **Monthly** | Re-test 1 music track and 1 post variant against YT Studio audio claim test in a private upload. Re-verify Remotion license terms (Asset Assembly §1). |
| **Quarterly** | Re-read `support.google.com/youtube/answer/1311392` to catch policy updates. Re-read IG Content Publishing API docs. Update this playbook if anything moved. |
| **Annually** | Full backup-account drill — log into the secondary IG / YT, post one test, verify it works. Refresh OAuth tokens / passwords. |
| **On takedown** | Run §6 immediate-response. Update risk register if a new pattern emerged. |

---

## Appendix A — Primary sources to bookmark

- YouTube Inauthentic Content policy: `support.google.com/youtube/answer/1311392`
- YouTube Copyright strike basics: `support.google.com/youtube/answer/2814000`
- YouTube AI/altered content disclosure: `support.google.com/youtube/answer/14328491`
- YouTube Data API videos.insert: `developers.google.com/youtube/v3/docs/videos/insert`
- IG Content Publishing API: `developers.facebook.com/docs/instagram-platform/content-publishing`
- X Copyright Policy: `help.x.com/en/rules-and-policies/copyright-policy`
- X Developer Agreement & Policy: `developer.twitter.com/en/developer-terms`
- Uppbeat license: `uppbeat.io/license`
- Epidemic Sound Personal License: `epidemicsound.com`
- YT Audio Library (per-track license): `studio.youtube.com` (Audio Library tab)
- FTC endorsement guides: `ftc.gov/business-guidance/resources/disclosures-101-social-media-influencers`
- EU AI Act (general-purpose AI provisions, applied 2026): `digital-strategy.ec.europa.eu/en/policies/regulatory-framework-ai`

UNVERIFIED in this pass: every URL above is the canonical entry point but exact 2026 wording must be re-checked. Dated assumptions in this doc derive from anchor research dated 2026-06-06.

---

## Appendix B — One-page decision tree

```
Have a draft post in queue/?
│
├── Original commentary present (§2.1, §2.2, §2.3)?  ── No → reject; send back to Drafting layer
│   Yes
│   │
├── Source attribution on-screen + permalink in caption (§2.4)?  ── No → fix in Asset Assembly
│   Yes
│   │
├── Source URL HEAD check live (§2.5)?  ── 404 → drop the post; archive screenshot only
│   Live
│   │
├── Music from cleared library (§2.6)?  ── No → swap track; re-render
│   Yes
│   │
├── Watermark intact (§2.7)?  ── No → re-capture screenshot with full UI chrome
│   Yes
│   │
├── Disclosure footer applied where applicable (§2.8, §8)?  ── No → add 2-line footer
│   Yes
│   │
├── Loudness normalised -14 LUFS (§2.9)?  ── No → re-run loudnorm pass
│   Yes
│   │
└── Publish to IG (manual) → wait ≥30 min → publish to YT (manual) → log to archive/
```

---

*Word count target met: ~3,100 words. Re-verify all UNVERIFIED claims quarterly. The single most-load-bearing assertion in this entire document — that pure tweet-screenshot+music is YPP-ineligible — is **VERIFIED** against `support.google.com/youtube/answer/1311392` (anchor claims #8-#11). Plan around it.*

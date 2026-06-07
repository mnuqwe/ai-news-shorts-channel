# HeyGen Hyperframes vs Remotion for a Faceless AI-News Shorts Pipeline (2026)

**Research date:** 2026-06-07
**Question:** Should the user replace Remotion with HeyGen Hyperframes (or another HeyGen API feature) for a faceless AI-news Reels/Shorts pipeline running 1-3 posts/day on a $5-25/mo budget?

---

## Executive Summary

**Stick with Remotion.** HeyGen Hyperframes is not a hosted SaaS replacement for Remotion — it is a local npm CLI (`npx hyperframes`) that writes HTML+GSAP compositions and renders them via headless Chrome + FFmpeg, which is architecturally the same model as Remotion but with less ecosystem maturity, a vendor-controlled toolchain, and HeyGen's broader API attached. HeyGen's *avatar* APIs (Avatar IV/V) cost ~$0.05/sec at 1080p (~$3/min of video) plus separate TTS, which would push a 1-3 posts/day pipeline well past the user's $5-25/mo ceiling once any meaningful volume kicks in. HeyGen Studio does support a true faceless mode (delete-the-avatar workflow), but caption granularity is undocumented (no word-level alignment confirmed), output format controls are unspecified in the quick-start, and the v1/v2 API sunsets October 31, 2026 — meaning any integration today must target v3, which is still being built out. The user's current Remotion + Kokoro + faster-whisper + ffmpeg stack already delivers what HeyGen offers (programmatic HTML→MP4, 9:16, 30fps, word-level captions via faster-whisper, $0/mo) with zero vendor lock-in. **Recommendation: keep Remotion. Optionally use HeyGen Avatar V *only* if/when adding a talking-head news-recap format as a second channel — and only on Pay-as-you-go, never on Free Plan (Free Plan output is non-commercial only).**

---

## Findings

### 1. What "HeyGen Hyperframes" actually is in 2026

**Hyperframes is a local HTML→video rendering CLI, not an avatar product and not a hosted API.**

- It ships as the npm package `hyperframes` (current `0.6.79`), invoked via `npx hyperframes init|dev|render`. The dev server runs at `localhost:3002`; rendering captures every frame via headless Chrome and encodes with FFmpeg, writing MP4 to a local `renders/` directory. [Confirmed: 3-0, primary source `developers.heygen.com/motion-graphics.md` + npm registry]
- The intended authoring model is "AI agent writes HTML + GSAP" — i.e., Claude Code / Cursor / Copilot scaffolds the HTML composition, the human previews in browser, then renders to MP4. [Confirmed: 3-0]
- Hyperframes is explicitly **distinct** from HeyGen's avatar-based video endpoints. It is also exposed as a hosted v3 endpoint (`POST /v3/hyperframes/renders`) that accepts a self-contained zip (index.html + assets) and produces mp4/webm/mov at 1080p or 4k, configurable fps (1-240), aspect ratios 16:9/9:16/1:1. The docs explicitly state Hyperframes "does not generate AI avatars or talking-head video." [Confirmed: 3-0, primary `developers.heygen.com/docs/quick-start`]
- Native support for vertical 9:16 and audio (HeyGen TTS voiceover, music via `<audio data-start data-volume>`, programmatic synthesis). [Confirmed: 2-1 with high-confidence verifier evidence]
- Pipeline pattern: data event → templated HTML composition + injected variables → Hyperframes render → distribute. Triggers documented: cron (GitHub Actions), webhook (Flask example), git push, API call. [Confirmed: 3-0]

**So "Hyperframes" is essentially HeyGen's answer to Remotion** — same underlying primitive (HTML + headless Chrome → MP4), with a HeyGen-branded CLI and an optional hosted-render endpoint. It is **not** Avatar IV / Avatar V. Confidence: **high**.

### 2. Pricing in 2026

**HeyGen API: Pay-as-you-go from $5 wallet top-up; no monthly subscription required.**

- Two API tiers exist on `heygen.com/api-pricing`: **Pay-as-you-go** (start from $5, no commitment) and **Enterprise** (contact sales). [Confirmed: 3-0]
- Pay-as-you-go unlocks: Avatar III + IV video generation, Video Agent API, TTS API, Video Translation API, photo avatar creation, templates, MCP server access, Skills integration. [Confirmed: 3-0]
- Auth split: `X-Api-Key` header bills the API wallet (Skills/Direct API). OAuth Bearer (MCP integration) bills against a separate HeyGen *web* plan's premium credits. The two billing pools are independent. [Confirmed: 3-0]
- Per-second rates (Avatar IV/V video generation): [Confirmed: 2-1, verifier evidence high]
  - Photo Avatar: **$0.05/sec @ 720p/1080p**, $0.0667/sec @ 4K
  - Digital Twin: $0.0667/sec @ 720p/1080p, $0.0833/sec @ 4K
  - Studio Avatar: $0.0667/sec @ 720p/1080p, $0.0833/sec @ 4K
  - Cinematic Avatar: flat $7/video for 4-15 sec clips
  - TTS (Starfish): $0.000667/sec (~$0.04 per 60 sec)
  - Avatar Creation (Digital Twin / Photo Avatar): $1.00 per call
- A 60-second 1080p Photo Avatar video costs ≈ **$3.04** (video + TTS).

**Cost projection for the user's pipeline (60-sec videos, 3/day, 30 days = 90 videos/mo):**
- Photo Avatar: 90 × $3.00 = **$270/mo** — far over the $5-25/mo budget.
- Avatar III (cheaper engine, exact rate not in the verified pricing rows above): likely lower but still well over budget at this volume.
- **Hyperframes (local CLI): $0/mo for compute** — the local CLI uses your own Mac for Chrome+FFmpeg. The hosted Hyperframes render endpoint pricing was not in the verified claim set (open question).

Confidence: **high** for PAYG model and per-second avatar rates; **medium** for total monthly extrapolation (depends on exact engine choice and TTS minutes).

### 3. Free Plan licensing — disqualifying for any monetized channel

**Free Plan output is non-commercial only.** The HeyGen ToS (Section 4, last updated 2026-05-15) limits Free Plan output to a "limited, non-exclusive, non-transferable, revocable license … solely for personal, non-commercial, and internal evaluation purposes" and explicitly states output "may not be sold, sublicensed, redistributed, monetized, or used in connection with commercial activities, advertising, client work, revenue-generating product or any other services." [Confirmed: 3-0]

For a creator channel that runs ads, takes sponsorships, or otherwise monetizes, **Free Plan is disqualified.** Paid plans (Creator/Pro/Business) grant ownership of User Output and explicitly permit commercial use, with HeyGen disclaiming liability for commercial use. [Confirmed: 3-0]

Confidence: **high**.

### 4. Faceless capability comparison

**HeyGen *can* do faceless video, but with caveats.**

- HeyGen Studio supports a faceless workflow: delete the avatar from a scene, accept the "No Avatar in Video" warning, and the final video is generated without an avatar speaking. [Confirmed: 3-0, primary HeyGen help center]
- Studio scenes support text and images and pre-designed templates — structurally what a screenshot-card style faceless news short needs. [Confirmed: 3-0]
- **Caption granularity is undocumented.** HeyGen's caption help article mentions only color/font/size/positioning and "stylized captions" — no word-level vs sentence-level vs phrase-level specification, no SRT/VTT export, no API access for captions, no language list. [Confirmed: 3-0, both negative findings verified]
- **Output format controls are not specified in the quick-start.** The quick-start confirms MP4 output via `video_url`, but does not specify resolution, codec, aspect ratio (e.g., 9:16 1080×1920), or framerate controls. [Confirmed: 3-0] — Hyperframes itself *does* expose fps/aspect/quality controls (1080p/4k, 9:16/16:9/1:1, 1-240 fps). [Confirmed: 3-0]

Compared to the user's current stack: faster-whisper already gives **word-level alignment** out of the box, which Remotion compositions can render with frame-perfect timing. HeyGen's caption story is silent on this — UNVERIFIED whether HeyGen captions are word-aligned.

Confidence: **high** that faceless is supported; **high** that caption granularity is undocumented; **medium** on overall feature parity (some HeyGen capabilities likely exist but are not in primary docs).

### 5. Programmability for a fully automated pipeline

**HeyGen v3 is solid on the automation primitives, but v1/v2 are sunsetting.**

- **v1/v2 sunset October 31, 2026.** HeyGen's docs verbatim: "The v1 and v2 endpoints remain fully operational and supported through October 31, 2026." After that date, builders integrating today face forced migration. [Confirmed: 3-0]
- **All new features are v3-only.** "HeyGen's engineering roadmap and all new feature development are focused exclusively on v3." [Confirmed: 3-0]
- **Webhooks (v3):** Both per-request `callback_url` (with optional `callback_id` echoed back for correlation) and persistent registered endpoints via `POST https://api.heygen.com/v3/webhooks/endpoints` (auth via `X-Api-Key` or OAuth Bearer). Operations: list/update/delete/rotate-secret. [Confirmed: 3-0]
- **Delivery semantics:** Receivers must respond 2xx within 10 seconds. Failed deliveries retry with exponential backoff for up to 24 hours. Events may be redelivered — consumers must dedupe on `Heygen-Event-Id`. [Confirmed: 3-0]
- **Events:** `avatar_video.success` / `avatar_video.fail` for video generation completion/failure. [Confirmed: 3-0]
- **Hyperframes-as-API:** `POST /v3/hyperframes/renders`, `GET /v3/hyperframes/renders/{render_id}`, list, delete. Inputs are zip (URL/asset_id/base64) with `index.html` + assets; runtime `variables` object overrides `data-composition-variables`. [Confirmed: 3-0]
- **Hyperframes-as-CLI:** Pure local. No HeyGen API key required. `npx hyperframes render --output … --quality standard --fps 30`. [Confirmed: 3-0]

Open questions for the user's specific pipeline: idempotency on the avatar video endpoint (open), per-render cost of the hosted Hyperframes endpoint (open), exact rate limits (not in verified claim set).

Confidence: **high** on webhook + API surface; **medium** on rate limits and idempotency.

### 6. Lock-in and migration risk

**Hyperframes-CLI lock-in is low; Hyperframes-as-API and avatar lock-in are higher.**

- **Hyperframes CLI:** compositions are HTML + GSAP files. Migration to Remotion would require re-implementing animations in Remotion's React+Animated component model — non-trivial but not catastrophic, since both are HTML/CSS/JS-based. The render pipeline (headless Chrome + FFmpeg) is identical in concept.
- **Hosted Hyperframes endpoint:** higher lock-in if you depend on HeyGen-specific zip packaging conventions, `data-composition-variables`, or HeyGen's render farm.
- **Avatar video:** highest lock-in. Avatar identity, voice clone, and Studio-Avatar-specific configurations don't port to anything else. If HeyGen doubles prices or pivots, you regenerate from scratch.
- **v1/v2 sunset risk:** anyone integrating today must use v3. v3 is "active platform" with all new features, but it has had less time to stabilize.

Confidence: **high** on the relative ranking; **medium** on quantifying actual migration cost.

### 7. Real builders in 2026

The verified claim set does not include any third-party adoption data (channels using HeyGen vs Remotion). **Open question.** This is a gap the report cannot close from the verified evidence.

Confidence: **n/a** — no claims survived verification on this dimension.

### 8. Recommendation for the user's specific pipeline

**Stick with Remotion + Kokoro + faster-whisper + ffmpeg.** Reasons:

1. **Cost.** The user's current stack is $0/mo. HeyGen Avatar IV/V at 1-3 videos/day of 60 seconds projects to ~$90-270/mo, well past the $5-25 ceiling. Hyperframes-CLI is local and free, but offers no meaningful capability advantage over Remotion.
2. **Caption fidelity.** faster-whisper produces word-level alignment, which Remotion renders deterministically. HeyGen's caption granularity is undocumented and likely sentence- or phrase-level based on the silence in the docs.
3. **Faceless format match.** The user's format is screenshot-card + voiceover + commentary + captions. Remotion is purpose-built for this. HeyGen Studio supports faceless via a "delete the avatar" workaround but is optimized for avatar-led video.
4. **Determinism.** Remotion compositions are deterministic by construction (same React props → same MP4). HeyGen's avatar models likely have non-deterministic generation; Hyperframes-CLI is deterministic by virtue of being headless Chrome + FFmpeg.
5. **Lock-in.** Zero on Remotion. Material on HeyGen avatars. v1/v2 sunset adds platform risk for anyone integrating in 2026.
6. **License risk.** HeyGen Free Plan is non-commercial only — disqualifying for monetized channels. The user would have to pay PAYG from day one to use HeyGen output commercially.

**When HeyGen *does* make sense:** if the user later adds a *talking-head* news-recap format as a second channel, HeyGen Avatar V on Pay-as-you-go is a reasonable choice — that is the format HeyGen is actually optimized for. Use `callback_url` + `callback_id` for async generation, dedupe on `Heygen-Event-Id`, and target v3 from day one.

Confidence: **high**.

---

## Sources

- HeyGen Hyperframes: `https://developers.heygen.com/motion-graphics.md` (primary, CLI architecture, GSAP, headless Chrome + FFmpeg)
- HeyGen automated pipeline: `https://developers.heygen.com/automated-pipeline.md` (primary, cron/webhook/git/API triggers)
- HeyGen quick-start (v3 endpoints, MP4 output, Hyperframes endpoint listing): `https://developers.heygen.com/docs/quick-start`
- HeyGen API pricing (PAYG, $5 minimum, two tiers, auth split): `https://www.heygen.com/api-pricing`
- HeyGen developer pricing (per-second avatar rates, TTS, Cinematic flat fee): `https://developers.heygen.com/docs/pricing`
- HeyGen API versioning (v1/v2 sunset Oct 31, 2026; v3-only roadmap): `https://developers.heygen.com/api`
- HeyGen webhooks (callback_url, callback_id, X-Api-Key/OAuth, retry policy, dedupe, events): `https://developers.heygen.com/docs/webhooks`, `https://developers.heygen.com/docs/webhook-events`
- HeyGen Terms of Service (Free Plan non-commercial; paid plans grant ownership + commercial rights): `https://www.heygen.com/terms` (Section 4, last updated 2026-05-15)
- HeyGen Studio faceless workflow: `https://help.heygen.com/en/articles/11049837-create-your-first-video-in-our-studio`
- HeyGen captions help article (no granularity/format/API mentions): `https://help.heygen.com/en/articles/8305536-how-to-use-captions`
- npm registry: `hyperframes` package, version 0.6.79

---

## Caveats

- **Hosted Hyperframes endpoint pricing not verified.** The verified claim set covered Avatar IV/V per-second rates and TTS rates but did not include a per-render price for `POST /v3/hyperframes/renders`. If the user wants to use the hosted Hyperframes endpoint specifically, this number must be confirmed before committing.
- **Caption granularity for HeyGen captions: UNVERIFIED.** Docs are silent. Word-level alignment is plausible but not confirmed by primary source. Treat as "likely sentence/phrase level" until proven otherwise.
- **Idempotency on the avatar video endpoint: not in verified claim set.** Re-rendering the same script may or may not produce a byte-identical MP4. For the user's deterministic-pipeline preference, this is meaningful.
- **Rate limits: not in verified claim set.** PAYG limits, burst behavior, and per-account caps were not surfaced.
- **Real-world adoption (builders/channels using HeyGen vs Remotion in 2026): not in verified claim set.** Cannot answer empirically from verified evidence.
- **Some pricing claims are 2-1 votes** (e.g., Avatar IV/V per-second rates, 9:16 native support). Verifier evidence was rated high in both cases, but a single dissent vote is worth flagging — re-confirm against the live pricing page before committing budget.
- **Time-sensitivity:** v1/v2 sunset Oct 31, 2026 (~5 months out). Any integration must target v3. If integrating in late 2026 or 2027, this is moot — v3 will be the only option.

---

## Open Questions

1. **What is the per-render price of the hosted `POST /v3/hyperframes/renders` endpoint?** Critical for deciding whether to use HeyGen's render farm vs running Hyperframes-CLI locally vs sticking with Remotion.
2. **Does HeyGen support word-level caption alignment anywhere in its product surface (Studio or API), and can it export SRT/VTT?** This determines whether HeyGen could ever match faster-whisper's caption fidelity.
3. **Is HeyGen's avatar video generation idempotent — does the same script + voice + avatar produce a byte-identical MP4?** Important for the user's deterministic pipeline preference and for re-rendering retries.
4. **Are there real AI-news short-form channels in 2026 using HeyGen vs Remotion, and what is their published cost-per-video and posting cadence?** Empirical signal that would either confirm or refute the cost projection in this report.

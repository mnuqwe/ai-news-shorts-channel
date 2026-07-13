# BinaryFeed → LinkedIn: Design Document

## 1. Direct answers

**Do image carousels work on LinkedIn as-is?**
Yes — but only in one form. Native swipeable image carousels were removed from LinkedIn in December 2023 and never came back (verdict: **confirmed**, corroborated by LinkedIn's own API docs — the "carousel" content type is sponsored-ads-only). Uploading the slide PNGs as a multi-image post will NOT replicate the Instagram experience: multi-image posts render as a **static grid/collage** with a 4:5 container cap and cropping beyond the first image (verdict: **confirmed**, LinkedIn Help primary source).

**The correct form is a PDF "document post":** concatenate the slides into one PDF and upload it via "Add a document." LinkedIn renders it as a swipeable flipbook, and it is currently the **#1 organic format by engagement rate** — 7.00% ER on company pages vs 6.45% multi-image, 6.00% video, 4.50% text (verdict: **confirmed** across three independent datasets: Socialinsider 1.3M posts, Buffer 1M+, AuthoredUp 3M+). Specs: PDF/PPT/DOC, ≤300 pages, ≤100MB, one document per post, title required, in-PDF links **not clickable**, embedded video renders as a static image, viewers can download the file (all **confirmed** against LinkedIn Help + API docs).

**Do the 1080×1350 renders work?** Yes, reuse them. The research contained a claim that square/A4-landscape is the recommended shape — that was **refuted** in fact-checking; the 2025-26 consensus (RedactAI, Pixpipe, Oktopost, Metricool, AuthoredUp) actively recommends 1080×1350 portrait 4:5 for document carousels. Honest caveat: the field genuinely splits between 4:5 and 1:1 (some practitioners report 4:5 cropping on desktop views), so this is "safe default," not "hard guarantee." One real constraint: keep every page the same ratio — LinkedIn fits mixed page sizes to one size.

**How should the text differ from Instagram clickbait titles?**
Fundamentally. LinkedIn's ranking is now semantic (the 360Brew LLM ranker — mechanism details are medium-confidence, but the behavioral findings are corroborated): engagement bait is explicitly penalized, hook/content mismatch is suppressed, and hashtags are nearly dead as a ranking signal (pages disabled Oct 2024; 0-3 max — **confirmed**). What replaces clickbait is **"value-bait"**: a literally-true, specific, number-led or contrarian claim naming the company/product in the first sentence — "OpenAI just cut inference costs 80%. Here's what changed." — not "YOU WON'T BELIEVE WHAT OPENAI DID." The hook must survive the mobile fold: **~140 characters before "…see more"** (**confirmed** across four independent measurements). And for document posts specifically, the caption should be **short (0-100 characters, 1.28x reach)** — the slides carry the content — the opposite of text-only posts where 1,000+ characters win (**confirmed**, though it's one vendor's dataset).

---

## 2. LinkedIn content strategy for BinaryFeed

### Format mix
| Priority | Format | Use | Evidence strength |
|---|---|---|---|
| 1 | **PDF document post** (2-3/week) | The carousel pipeline's output; single-story deep-dives and "top N" listicles | Confirmed, 3 independent datasets |
| 2 | **Text roundup** (1/week) | The Rundown AI's proven template (verbatim-verified): recurring branded opener + 8-9 numbered stories, one bold headline sentence + 1-2 plain sentences each, "Follow BinaryFeed" close | Confirmed by direct page observation |
| 3 | **Native vertical video** (0-2/week, experiment) | Crosspost existing 9:16 reels. Video reach fell 36-72% YoY, but per-impression engagement rose — the "video is dead" framing was only rated *plausible*. Treat as a reach experiment, never the lead format | Contested |
| Never | **Link posts / link-dump roundups** | Worst format platform-wide (3.25% ER); The Neuron's link-dump playbook gets 1-3 reactions at 13.7K followers | Confirmed |
| Rarely | **Multi-image** | Only for photo-led stories; wins likes, loses engagement rate; renders as grid | Confirmed |

### Copy formula (per document post)
1. **Hook**: line 1 under ~60 chars, everything important within ~140 chars. Rotate three patterns: bold stat ("Anthropic just cut Claude API prices 60%."), contrarian ("Everyone's wrong about the Gemini launch."), tension + reveal ("Many doubted Meta's AI position. Then yesterday happened." — the Rowan Cheung pattern, observed live).
2. **Body**: for document posts, keep total caption tight — 0-100 chars is the top-reach band; at most add 2-3 short lines of context. (For text-only posts, invert: 800-1,300+ chars, one sentence per line, ≤4-line paragraphs, ~4th-6th grade reading level.)
3. **CTA**: exactly one specific, low-effort question ("Would you ship on this model or wait?"). Questions get ~77% more comments; comments weigh roughly 2x likes. Never "follow for more" as the caption CTA.
4. **Hashtags**: 0-3, at the end, treated as labels not levers.
5. **Links**: default zero-click — "Source: The Verge" as plain text. The "link in first comment" trick is **contested** (Buffer says harmless, two 2026 sources say deboosted); safest pattern is no link, or link added after early engagement with preview removed.

### Slide design (what changes vs Instagram)
- **Keep**: 1080×1350 dimension, BinaryFeed branding/logo, the grid layout. A verified case study (n=1, weak but directional) reused identical Instagram Canva graphics as a LinkedIn PDF successfully — identical visuals are not punished.
- **Change**: reduce text density (≤60 words/slide, ~24pt minimum body text, one idea per slide); trim to **6-8 substantive slides** (hard range 5-15) — drop filler/outro slides from the IG deck; lean cleaner/editorial vs neon (minimal high-contrast decks demonstrably perform); slide 1 = knowledge-gap hook built from a real number in the story.
- **Replace the final slide**: no "link in bio," no swipe-up cues, no tappable buttons (nothing in the PDF is clickable). Instead: restate the takeaway + **"Save this"** framing — saves are reportedly worth ~5x a like (single-vendor number, but directionally corroborated) and documents are saved at 2.6x their content share.
- **Give the PDF a real title** (required field, shown publicly, discovery signal) — never `output.pdf`. Avoid relative time markers ("yesterday", "breaking") in slide text: posts resurface for 2-3 weeks.
- **QA before posting**: document posts cannot be edited after publish (only the caption can) — the existing review checkpoint covers this.

### Cadence & ops
- **2-5 posts/week, max 1/day** (back-to-back same-format posts suppress reach; this is the opposite of IG's volume game). Tue-Thu; hour-of-day data conflicts (8-10am vs 3-8pm) — A/B it.
- **Work the first 60-90 minutes**: post only when someone can reply to comments (replies lift engagement ~30%; the 5.2x "3 commenters in 60 min" figure is single-source, but LinkedIn officially confirms early engagement drives distribution). Don't post-and-ghost.
- **Honest calibration**: platform-wide reach fell 34-50% in 2025 and LinkedIn is moving to limit detectable AI-generated content (May 2026). Expect small absolute numbers early; measure saves + engagement rate, not likes. The AI-content crackdown makes the existing human review checkpoint strategically important, not just operationally.

---

## 3. Pipeline integration design

Guiding principle from the codebase map: LinkedIn is **a second text artifact + a PDF assembly step**, not a new creative pipeline. Everything lives under `output/batch/<batch_id>/linkedin/` — the stale-output sweep and `_prune_stem_siblings` in `scripts/make_grouped_carousel.py` glob only the top level (verified in the map), so a subdir is safe, exactly like the existing `reels/` precedent.

### Phase 1 — LinkedIn text + PDF from existing renders (smallest useful thing)
No new dependencies, no renderer changes, ships in a day.

1. **LinkedIn post copy** — `scripts/pipeline/caption.py`: add `generate_linkedin_caption()` alongside `generate_caption()` (line 112). Same Claude-call + fallback pattern, new rubric: value-bait hook ≤140 chars pre-fold, ≤100-char total caption for the document post plus one closing question, 0-3 hashtags, no HASHTAG_BANK, plain-text source attribution, no "follow @binaryfeed" CTA. Write via `write_caption_md(..., platform='linkedin')` → `linkedin/post.md`. Call it best-effort in `make_grouped_carousel.py main()` right after the existing `write_caption_md` call (lines 1130-1137).
2. **Tone source of truth** — add a `caption_linkedin` budget row + tone note to `voice/voice.md` (the doc already models per-platform fields `caption_ig`/`caption_yt`; the prompts cite this file, so rules live here, not scattered in builders).
3. **PDF assembly** — new helper (e.g. `scripts/pipeline/linkedin_pdf.py`) called from `build_carousel()` after the slide loop: no PDF lib is installed, but **Playwright ≥1.60 + Chromium already are** — write a temp HTML with one `<img>` per page, `@page { size: 1080px 1350px; margin: 0 }`, and call `page.pdf(prefer_css_page_size=True)`. Pixel-exact, lossless PNG embedding, zero new deps. For video slides, extract a representative frame via ffmpeg (or reuse the existing chroma-plate composite as a still) since embedded video renders static anyway. Output: `linkedin/binaryfeed-<topic-slug>.pdf` — a descriptive filename, because the document title is public.
4. **Dashboard handoff (manual publish, mirrors IG 1:1)** — `scripts/dashboard/server.py`: add a `platform` param to `api_get_caption`/`api_generate_caption` (lines 868-902) routing to `linkedin/post.md`; add the artifact to `_scan_dir_for_posts`'s sidecar list (line 275). `produce.html`: a "LinkedIn" tab + copy button next to the 📝 Instagram caption tab (lines 218-226). Operator flow: copy text → `/api/open-folder` → drag PDF into LinkedIn's "Add a document" → paste → post → reply to comments for an hour.

Phase 1 deliberately reuses the Instagram slides unmodified (evidence says identical visuals are fine; copy is what must change) and reuses 1080×1350 (the "must convert to square" claim was refuted).

### Phase 2 — `--platforms` flows through the run like `--formats`
1. `scripts/run_pipeline.py`: `VALID_PLATFORMS = ('instagram', 'linkedin')` + `--platforms` argparse flag (default `instagram`), validated exactly like `--formats` (line 73, lines 274-330). Gate the Phase-1 LinkedIn pass on it in the Stage-4 produce block (lines 501-564), appending to `produced_dirs` with `fmt='linkedin'` so it lands in the batch manifest via `save_batch` and emits a `produce:item` marker.
2. Carry `platforms` in the `rank:picked` and `produce:start` markers (lines 451-452, 502) so History/stages display the mix.
3. `server.py`: add a `platforms` checkboxes param to the `PIPELINE` dict (lines 161-193) — `pipeline.html` renders checkboxes params generically, zero HTML changes — and append `--platforms <csv>` in `api_pipeline_run` (lines 419-488), the same pattern as `formats`/`ratio`/`review`.
4. `discovery_log.save_batch`: add a `platform` field per member so `/api/batches` can group per destination.

### Phase 3 — LinkedIn-native rendering (deck trim, theme, LinkedIn cover)
1. **Per-story LinkedIn copy at enrich time**: add optional `linkedin_post` to `EMIT_VIDEO_DRAFT_TOOL` in `scripts/auto_draft.py` (lines 48-140), add it to `_PROSE_FIELDS`, and add its writing rule to `prompts/make-video-draft.system.md` (the current headline rules literally say "Instagram indexes this text" — this file is where the platform split starts). It flows into `candidate['draft']` and `output/enrich/<batch_id>.json` with zero plumbing changes.
2. **LinkedIn cover title**: generate a second title variant in `run_pipeline._generate_title()` (lines 90-147) — knowledge-gap hook instead of engagement-first — stashed in `group_config.yaml` via `engine._write_group_config` (lines 704-753).
3. **Theme, not fork**: thread a `theme` dict from config into `POST_DATA` in `make_carousel.py stage_cover()` (lines 249-266); have `carousel-slide/index.html` (and its 3 siblings) read `POST_DATA.theme` in the boot script and `setProperty` the ~8 `:root` vars (`--bg`, `--grad`, `--gray-2`, `--font`) — white/light background, single muted accent, editorial type. Alternative (per `.claude/rules/templates.md`, requires `template.yaml` sidecar + TEMPLATES.md docs + config-field-reference update either way): a `carousel-slide-linkedin/` sibling dir. The theme-block route is cleaner and the rule still requires documenting the new `theme:` config field.
4. **LinkedIn slide pass**: re-render a trimmed 6-8 slide deck (drop outro/filler, swap final slide for save-CTA + question) into `linkedin/`, with render-cache fingerprints namespaced as `linkedin/slide_N` in `.render_cache.json`. Optionally add a `linkedin/` case to the dashboard gallery matcher (server.py lines 260-262), mirroring `reels/` handling.

### Phase 4 — later, only if warranted
- **Curation flag**: a `linkedin_eligible` boolean in the relevance step — `channel.yaml`'s `tone_fit` judges "MAXIMUM Instagram engagement"; a `tone_fit_linkedin` block + platform arg to `judge_relevance` keeps memes IG-only and professional-relevance stories (funding, model releases, enterprise, policy, dev tools) flowing to LinkedIn.
- **API publishing**: the Community Management API fully supports document/multi-image/video posting (**confirmed** against current API docs) but vetting requires a **registered legal organization + business email + verified Page super admin** — likely a blocker for a side project. Buffer bridges it (schedules PDF document posts, .pdf only — the Phase-1 PDF artifact is the contract either way). Manual posting is fine at 2-5 posts/week; do not attempt scraping/unauthenticated automation (guest LinkedIn returns HTTP 999 on activity feeds — directly observed).
- Reel crossposting via `make_reel.py`'s `write_reel_caption_md` seam (`<stem>.caption.linkedin.md`, lines 358-366).

---

## 4. Decisions (resolved 2026-07-11)

1. **Identity: personal profile.** LinkedIn copy is generated in first-person analyst voice under the user's own name (founder-led pattern; company pages get ~2% feed share). A page can be added later as a dual-target.
2. **Curation: filtered lane.** Add a `linkedin_eligible` judgment — professional-relevance stories (model releases, funding, enterprise, dev tools, policy) go to LinkedIn; memes stay IG-only. This pulls part of Phase 4's curation flag forward.
3. **Visuals: reuse the IG look for now.** Phase 1 ships existing neon 1080x1350 slides in the PDF unmodified; the Phase-3 editorial re-theme waits for metrics.
4. **Still open**: legal entity for API automation (defaults to manual/Buffer — do not design toward the API); 4:5 vs 1:1 (defaulting to reuse 4:5).

## Original open decisions (for reference)

1. **Personal profile, company page, or both?** This is the biggest lever and only you can pull it: company pages get ~2% of feed share and identical content from a personal profile gets ~2.75x impressions / 5x engagement (confirmed; every winning AI-news brand is founder-led — Zain Kahn 1M vs his page's 133K). Are you willing to post BinaryFeed content under your own name, page-only, or dual-target (analyst-note voice on the profile, branded roundup on the page)? The pipeline design supports any answer, but the strategy's ceiling depends on it.
2. **Legal entity for API automation — or accept manual/Buffer forever?** API posting requires a registered legal organization and a business email, and rejection is permanent per app. If BinaryFeed will never be an entity, Phase 4 automation is Buffer (paid) or manual, and we should not design toward the API.
3. **Aspect ratio policy: reuse 4:5 as-is or add a 1:1 LinkedIn variant?** Evidence favors reusing 1080×1350 (the anti-portrait claim was refuted), but a minority of practitioners report desktop cropping at 4:5 and prefer square. Phase 1 assumes reuse; if you want square, Phase 3 grows a ratio key in `RATIO_DIMS`/`RATIOS`. Only you can decide whether desktop viewers matter enough to double render time.
4. **Curation: mirror every batch, or a filtered/weekly lane?** Options: (a) every grouped batch gets a LinkedIn variant (simplest, but LinkedIn caps at ~1 post/day and punishes off-niche content), (b) `linkedin_eligible` filter for professional-relevance stories, (c) one weekly "top stories" roundup deck. This is an editorial identity choice — "AI news for professionals" vs full-feed mirror — that also determines how much of Phase 4 to build.
5. **How much visual re-theme?** Phase 1 ships the Instagram neon look in the PDF (evidence says it won't be punished); Phase 3's editorial theme is real work. Do you want LinkedIn to look like BinaryFeed-on-Instagram, or a distinct cleaner BinaryFeed-for-work skin? This gates whether Phase 3's theme block is worth building at all.
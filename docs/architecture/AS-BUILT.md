# AI News Shorts — As-Built Architecture

> **This is the authoritative description of the system as it actually exists in code today.**
> Last verified against the codebase: 2026-06-20.
>
> The companion file [`architecture.md`](architecture.md) is the **original 2026-06-06 design** (VPS + Notion + n8n + RSSHub + Remotion + ElevenLabs). The build diverged substantially from that design — none of those services have code in this repo. Read `architecture.md` only for the historical rationale (its ADRs are still worth reading); read **this file** for what runs.

---

## 1. TL;DR

A self-contained, **local, human-driven** content pipeline that turns AI-news source posts into Instagram/YouTube short videos and Instagram carousels. There is **no database, no Notion, no VPS, no scheduler, and no auto-posting** — everything runs on the operator's Mac, on demand, and writes to local disk.

The center of gravity is the **Autopilot TUI** (`scripts/autopilot.py`, a [Textual](https://textual.textualize.io/) app under `scripts/tui/`), which walks five linear screens:

```
Start → Candidates → Setup (per item) → Dashboard → Results
scrape   multi-select   pick template     produce      review
```

Behind the TUI sits a **headless engine** (`scripts/pipeline/engine.py`) with a three-verb contract — `discover → enrich → produce` — that the TUI drives but never couples to (the engine is dependency-injected, so `autopilot_demo.py` swaps in a fake). Production shells out to one of four standalone **media CLIs** (`make_video.py` / `make_simple_video.py` / `make_carousel.py` / `make_grouped_carousel.py`), which render via **HyperFrames** (HTML + GSAP → headless-Chrome MP4/PNG) plus **Kokoro-82M** TTS, **faster-whisper** captions, and **ffmpeg** for the audio mix and mux.

Every LLM step — niche relevance, template ranking, thematic grouping, script drafting — uses **Claude Sonnet 4.5** through the **Anthropic API if `ANTHROPIC_API_KEY` is set, else the `claude` CLI, else a deterministic/neutral fallback**. Nothing crashes when the LLM is unavailable.

**Recurring cost as built: $0/month.** Local TTS, local render, local Mac, Claude Code subscription (or local fallbacks).

---

## 2. Two pipelines: live vs legacy

A new contributor's first confusion is that the repo contains **two** pipelines. Only the first is actively developed.

| Pipeline | Status | Entry point | What it is |
|---|---|---|---|
| **Autopilot TUI (live)** | ✅ **primary** | `scripts/autopilot.py` → `scripts/tui/` → `scripts/pipeline/engine.py` | Scrape Reddit/URLs → niche-filter → pick template → render. The live path. |
| **Standalone media CLIs (live)** | ✅ **primary** | `scripts/make_*.py` | One YAML (or flags) → one piece of media. Invoked directly *and* by the engine's `produce()`. |
| **`render_post.py` (Layer 3→4)** | ⚠️ **partial** | `scripts/render_post.py` | A working `script.json → final.mp4` renderer, but its inputs (`posts/<date>/<slug>/`) are only produced by the doc-only `/draft-top-3` command — the end-to-end chain isn't wired in code. |
| **Batch ingest + prefilter (legacy)** | 🗄️ **legacy/one-shot** | `scripts/ingest.py`, `scripts/prefilter.py` | Real, deterministic Python. Ran end-to-end **once** (2026-06-06: 4143 raw → 30 filtered). No cron re-runs it; the live path only *reads* the resulting `data/raw/*.jsonl`. |
| **Slash-command editorial layer (legacy)** | 🗄️ **design-only** | `docs/claude-commands/*.md` | `/ingest-today`, `/rank-today`, `/draft-top-3`, `/assemble-queue` are **prompt docs, not installed commands**. They work only if the operator copies them into `~/.claude/commands/`. |
| **RSSHub + Redis + Notion/Telegram/R2/n8n** | ❌ **unused / never built** | `infra/docker-compose.yml` (RSSHub+Redis) | RSSHub+Redis run locally only to back the X routes in `sources.yaml` consumed by the *legacy* `ingest.py`. Notion, Telegram, Cloudflare R2, n8n, MiniLM, ElevenLabs, Remotion, and `feedback_loop.py` have **zero code** in the repo. |

The rest of this document describes the **live** pipeline. The legacy pipeline is summarized in §10.

---

## 3. Live pipeline — high-level diagram

```
┌─────────────────────────────────────────────────────────────────────────┐
│ scripts/autopilot.py  →  scripts/tui/  (Textual app, 5 screens)           │
│                                                                           │
│  Start ──► Candidates ──► Setup(×N) ──► Dashboard ──► Results              │
│   │            │             │             │            │                 │
│   │ sources    │ select +    │ AI-rank     │ enrich +   │ open output     │
│   │ dict       │ AI-group    │ template    │ produce    │                 │
└───┼────────────┼─────────────┼─────────────┼────────────┼─────────────────┘
    │            │             │             │            │
    ▼  (threaded workers, results marshalled back via call_from_thread)
┌─────────────────────────────────────────────────────────────────────────┐
│ scripts/pipeline/engine.py   —   discover · enrich · produce              │
│                                                                           │
│  discover(sources) ─► scripts/pipeline/sources.py                         │
│    • Playwright scrape r/<sub>/hot/  (Reddit JSON now needs OAuth)         │
│    • pasted URLs (fetch_post_playwright)                                   │
│    • on-disk RSS  (newest data/raw/*.jsonl — does NOT run ingest.py)       │
│    • merge/dedup/sort by engagement                                       │
│    • OPTIONAL: relevance.judge_relevance() — channel.yaml LLM niche judge  │
│                                                                           │
│  enrich(candidate) ─► fetch post · screenshot · download media (yt-dlp)   │
│    · scrape comments + linked article · auto_draft.draft_from_topic()     │
│                                                                           │
│  produce(item, template) ─► write config YAML ─► subprocess:              │
│         .venv/bin/python scripts/make_{carousel,video,simple_video}.py    │
└─────────────────────────────────────────────┼─────────────────────────────┘
                                               ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ Render core  (scripts/render_helpers.py, shared by all CLIs)              │
│   Kokoro-82M TTS ─► faster-whisper captions ─► ffmpeg loudnorm+duck mix    │
│   ─► npx hyperframes render --gpu  (HTML+GSAP → silent MP4)                │
│   ─► ffmpeg mux (verify 1080×1920 @30) ─► thumbnail ─► metadata            │
└─────────────────────────────────────────────┼─────────────────────────────┘
                                               ▼
                          output/autopilot/<id>/  (local disk)
                          final.mp4 / cover.png / slide_N.* / metadata.json
```

---

## 4. The Autopilot TUI (`scripts/tui/`)

A [Textual](https://textual.textualize.io/) `App` (`scripts/tui/app.py::AutopilotApp`) that owns an **in-memory** `RunState` and routes between five `Screen`s via `push_screen`/`pop_screen`. **There is no persisted run state** — quitting loses everything except the on-disk artifacts the engine wrote.

### 4.1 The five screens (state machine)

| # | Screen (`scripts/tui/screens/`) | Role | Key bindings |
|---|---|---|---|
| 1 | `start.py` `StartScreen` | Pick subreddits (persisted to `data/tui_sources.yaml`), toggle RSS, paste URLs | `enter` add sub/URL · `-` remove · `enter`/button start |
| 2 | `candidates.py` `CandidatesScreen` | `DataTable` of discovered candidates with per-row template eligibility; multi-select; AI grouping | `space` toggle · `a` all · `g` AI group (cycles) · `l` open in browser · `?` help · `enter` queue |
| 3 | `setup.py` `SetupScreen` | Loops once per queued item; AI-ranked format/ratio/template picker + slide count | `enter` confirm · `s` skip · `b`/`esc` back · `l` open |
| 4 | `dashboard.py` `DashboardScreen` | One row per queued item; sequential production with stall detection + per-item cancel | `c` cancel active · `l` toggle log · `q` quit |
| 5 | `results.py` `ResultsScreen` | Summary per item (status, output path, warnings) | `o` open output · `q` quit |

A persistent `StatusFooter` (`footer.py`, docked across all screens) shows the active item's `<glyph> · <detail> · ⏱ <idle>s`, refreshed by the App's 1-second tick.

### 4.2 Concurrency & the report contract

- All heavy engine work runs in **threaded Textual workers** (`group='discover'|'grouping'|'rank'|'produce'`). Thread→UI updates always go through `call_from_thread`.
- The single engine↔UI seam is the **`Report` callback**: `Report = Callable[[str, str, Optional[float]], None]` = `report(stage, message, pct)` (defined in `scripts/pipeline/__init__.py`). The engine never imports Textual; the TUI supplies `make_report` (`reporting.py`), and headless mode supplies a `print` lambda.
- **Stall detection is time-based.** `make_report` stamps `item.last_update` (monotonic clock) on every `report()` call. The 1s tick computes `idle = now - last_update` and `state.stall_badge(idle)` colors the row: `>30s` → red "stalled", `>10s` → amber "working" (`STALL_SECONDS` / `WORKING_SECONDS` in `state.py`). Long black-box operations (Playwright scrape, 15–30s LLM judge) emit a **heartbeat every 2s** so a healthy run never shows "stalled" (see §6.3).

### 4.3 Cancellation (cooperative, per-item)

Dashboard `c` → `app.request_cancel(idx)` sets a `threading.Event` in `_cancel_events[idx]`. `engine.produce()` polls that event on each subprocess stdout line, `SIGTERM`s the orchestrator child (waits 5s, then `kill`), and raises `engine.CancelledError`. The batch worker catches it, marks that **one** item `cancelled`, and advances — a cancel never kills the whole batch.

### 4.4 Demo mode

`scripts/autopilot_demo.py` launches the **identical TUI** against a `SimpleNamespace` stub engine (12 hardcoded fake candidates, no network/render). This is the dependency-injection seam in action: `AutopilotApp(engine=stub)`. `--slow` adds fake per-step delays to watch the progress/stall timers tick.

---

## 5. The engine core (`scripts/pipeline/engine.py`)

The orchestration spine. Three verbs, plus the typed state objects in `state.py` and the template registry in `registry.py`.

### 5.1 `discover(sources, report) → list[candidate]`

Thin re-export of `sources.discover` (see §6).

### 5.2 `enrich(candidate, fmt, report) → candidate`

Mutates one candidate into a render-ready one. Creates `output/autopilot/<id>/` (id = `candidate["id"]`, else `sha1(url)[:12]`, else `"unknown"`), then:

1. `fetch_post_playwright(url)` → post body + screenshot bytes → `screenshot.png` (with a `_fallback_screenshot` retry if empty); writes `post.json`.
2. `_download_media` → video via `yt-dlp` (`download_video_ytdlp`), gallery/image via `download_file`, into `media/`. **Video-download failure is a non-fatal WARNING** — it appends `"video couldn't download — used screenshot"` and falls back to the screenshot.
3. `_deep_enrich` → scrapes top Reddit comments + linked-article text (both via Playwright, both swallow errors) for richer drafts.
4. `_draft` → `auto_draft.draft_from_topic(topic, text)` (Claude). On failure, returns a minimal `{hook, headline}` fallback rather than raising.
5. Writes `enriched.json`.

### 5.3 `produce(item_or_candidate, template, fmt, report, cancel_event) → Path`

1. `_write_config` writes a per-orchestrator config YAML (`carousel_config.yaml` / `video_config.yaml` / `simple_config.yaml`) into the item dir. For carousels it stages the cover media into `slides/01.<ext>`, resolves the BinaryFeed logo by media brightness (`_resolve_logo` / `_media_is_dark`, dark/light/hidden), and computes slide count (**explicit user `_total_slides`, else 1** — one-slide-per-news: a solo post is a single cover image; `recommended_slides` is no longer used. Related posts become a roundup carousel via `produce_group` / `make_grouped_carousel.py` instead).
2. `_build_command` maps the `Template` to a verified CLI invocation:
   - `make_carousel.py`: `--config --output` + kind flag (`--slide`/`--screenshot`/`--static`; **`cover` auto-downgrades to `--static` when no music**) + `--ratio`.
   - `make_video.py`: `--template --output-dir`.
   - `make_simple_video.py`: `--output --template`.
3. `subprocess.Popen` runs it (`cwd=REPO_ROOT`, stderr merged into stdout), forwarding **every stdout line** through `report("produce", line, None)`. Non-zero exit → `RuntimeError(f"{orchestrator} exited {code}: {last-10-line tail}")`.
4. For a multi-slide carousel cover, `_generate_inner_slides` renders slides 2..N via additional `make_carousel.py --slide` subprocesses.

> **Hardcoded interpreter:** the engine shells out to `REPO_ROOT/.venv/bin/python` (the `PYTHON` constant). Subprocess isolation — not in-process imports — is the deliberate boundary between the engine and the renderers.

### 5.4 Subject-brand routing (`_brand_key`)

Maps a candidate's `title + source_handle` to a brand key in `assets/brands/_registry.json` (`anthropic`/`google`/`openai`/`meta`/`mistral`/`xai`, else `_default`). Matching is on **whole words** (tokenized on non-alphanumerics) so `meta` doesn't match inside `metaphor`. Used by the video path; the carousel path hardcodes BinaryFeed defaults.

### 5.5 State objects (`state.py`) & registry (`registry.py`)

- `ItemState` (dataclass) carries `stage` (`queued|rank|enrich|produce|done|error|cancelled`), `message`, `pct`, `last_update`, `candidate`, `format`, `template`, `output_dir`, `warnings`.
- `registry.load_templates(dir)` globs `renderer/templates/*/template.yaml` into frozen `Template` dataclasses (`name`, `kind`, `orchestrator`, `ratios`, `fits`, `inputs`, `carousel_kind`). Loaded **once** at app boot, cached on `RunState.templates`. A malformed sidecar is skipped with a warning — never fatal.

---

## 6. Live discovery & sources (`scripts/pipeline/sources.py`, `scripts/fetch_reddit.py`)

### 6.1 What gets scraped

`discover(sources, report)` takes a dict `{reddit_subs, rss_feeds, pasted_url, pasted_urls, limit}` and gathers candidates from three readers:

- **`read_reddit`** → for each subreddit, `_scrape_subreddit` launches **headless Playwright Chromium** on `https://www.reddit.com/r/<name>/hot/`, grabs `page.content()`, and regex-extracts every `<shreddit-post>` element's attributes. (Reddit's JSON API now requires OAuth, so the live path scrapes rendered HTML with a spoofed desktop Chrome UA.)
- **`read_url`** → one `fetch_post_playwright(url)` per pasted URL.
- **`read_rss`** → reads the **lexicographically-newest** `data/raw/<date>.jsonl` read-only. **It does not run `ingest.py`** — it passively consumes whatever the legacy batch path last archived.

Counts like `"1.2k"` are parsed by `_parse_count`. `_merge_dedup_sort` collapses by `dedup_key` (url, else id) keeping higher engagement, then sorts descending by `(score, num_comments)`.

### 6.2 yt-dlp cookie handling (deliberate design rule)

`download_video_ytdlp` (in `fetch_reddit.py`) tries cookies from **Safari, then Firefox, then none — Chrome is deliberately excluded** because yt-dlp decrypting Chrome's cookie store triggers the macOS "Chrome Safe Storage" Keychain popup (commit `19f546a`). `scripts/probe_video_cookies.py` exists to verify which source actually works, with the same exclusion.

### 6.3 Black-box heartbeat

A daemon thread (`_heartbeat`) fires `report("discover", "scanning r/x…", None)` every 2 seconds during blocking Playwright scrapes **and** during the long relevance-judge call, so the UI stall timer (§4.2) stays fresh. `pct` stays `None` (indeterminate) for these stages.

---

## 7. The live LLM layer (`relevance.py`, `ranking.py`, `grouping.py`)

All three modules use the same **three-tier fail-open cascade**: Anthropic API (if `ANTHROPIC_API_KEY`) → `claude` CLI (if `claude` on `PATH`) → deterministic/neutral fallback. **None ever raise; none ever crash discovery.**

### 7.1 Niche-relevance judge (`relevance.py`)

The "content editor". `judge_relevance(candidates, report)` scores every candidate **0–10** against the editable niche profile in [`channel.yaml`](../../channel.yaml) (`name`, `audience`, `niche`, `in_scope`, `out_of_scope`, `tone_fit` — passed verbatim as the LLM rubric), returning `{c0: {relevance, keep, reason}, …}`.

- **Kill switch (fail-SAFE):** `relevance_enabled()` reads `channel.yaml relevance_filter`. Absent / malformed / missing file → **off** → pure engagement ordering. (Note the asymmetry: the *kill switch* defaults OFF, but the *judge* fails OPEN.)
- **Synthetic keying:** verdicts align to candidates by positional key `c{i}`, **not** the candidate's own id (scraped ids are often empty). The prompt sends only `key/title/source/body[:300]` — never the bulky `raw`.
- **Coverage floor:** if the model returns valid verdicts for `< 50%` of candidates (`COVERAGE_FLOOR=0.5`), the whole call is treated as failed → neutral keep-all. `max_tokens` is sized `min(8192, 64+48n)`; `stop_reason=='max_tokens'` is treated as an error so a truncated array cascades rather than silently dropping posts.
- **Re-ranking:** `sources._apply_relevance` drops `keep=false`, then sorts by `final_score = relevance·10 + norm_engagement·3` (engagement zero-floored so negative Reddit scores can't sign-flip the order). Relevance is weighted ~3.3× heavier than engagement so substance beats virality.

### 7.2 Template soft-ranking (`ranking.py`)

- `hard_filter(candidate, templates, fmt, ratio)` is a **free, code-only** gate returning `(eligible, rejected)` — rejects on `kind != fmt`, `needs_media` with no media, or ratio mismatch. Drives both the Screen-2 eligibility column and the Screen-3 picker, so the picker can never offer a template that would fail.
- `rank_templates(...)` then scores the eligible set **0–5** via the cascade; the deterministic `_fallback_scores` uses each template's `fits` block (media 2.0 + text 2.0 + base 1.0). Results are memoized in `RunState.rank_cache` keyed `(id, fmt, ratio)`.

### 7.3 Thematic grouping (`grouping.py`)

`suggest_groups(candidates)` clusters related posts into themed multi-slide carousels (no-ops unless ≥4 candidates); `find_theme(candidates)` derives `{title, angle, slide_order}` for a manual 2+ selection. Both fail to empty (no grouping = each post standalone).

> **Model id:** `ranking.py` defines `RANK_MODEL = "claude-sonnet-4-5"`, reused by `relevance.py` and `auto_draft.py`. `grouping.py` hardcodes a different, dated id `"claude-sonnet-4-20250514"` — a minor inconsistency worth reconciling (see §11).

---

## 8. Drafting & the render core

### 8.1 Auto-draft (`scripts/auto_draft.py`)

`draft_from_topic(topic, text)` is the Claude drafting helper. It loads `prompts/make-video-draft.system.md`, substitutes the `{{voice.md}}` token with [`voice/voice.md`](../../voice/voice.md), and forces the `emit_video_draft` tool (model `claude-sonnet-4-5`, API → `claude` CLI fallback). Returns a draft dict (`hook`, `headline`, `body_bullets`, `commentary_line`, `cta`, `voiceover_script`, `voiceover_duration_sec`, `recommended_slides`, …). **There is no separate Haiku judge model and no prompt caching** (both were in the original design); `src/drafting/client.py` does not exist.

### 8.2 Render core (`scripts/render_helpers.py`)

The deliberate de-duplication seam — `render_post.py` and all `make_*.py` CLIs import its primitives and spec constants. The render path:

1. **Screenshot** — `capture_screenshot` (Playwright, 1080×1350 @2× DSR, 2 attempts).
2. **TTS** — `generate_voiceover` runs **Kokoro-82M** (`KPipeline(lang_code='a')`, default voice `af_alloy`, 24 kHz → MP3). Enforces a hard **+0.5s overrun tolerance** vs the target duration — a too-long VO raises and demands a shorter re-draft.
3. **Captions** — `transcribe_captions` runs **faster-whisper large-v3** (`int8`, `word_timestamps=True`) → flat `words.json`; `write_srt` groups 6 words/cue.
4. **Music mix** — `mix_audio`: one ffmpeg `filter_complex` — music looped/trimmed/faded, loudnormed to **−22 LUFS**, attenuated, then **sidechain-ducked (8:1)** under the voiceover (loudnormed to **−16 LUFS**), amixed `1.0 0.7`. (Targets are constants `FFMPEG_LOUDNORM_TARGET_LUFS=-16`, `_MUSIC_LUFS=-22`, `_TRUE_PEAK=-1`, `_LRA=11`.)
5. **Render** — `render_video` runs `npx hyperframes render --input <dir> --output <mp4> --fps 30 --quality standard --gpu` (`cwd=renderer/`), producing a **silent** MP4.
6. **Mux** — `mux_final` muxes silent video + mixed audio (libx264/AAC), then **ffprobe-verifies the output is exactly 1080×1920 @ ~30fps** (fail loud).
7. **Thumbnail + metadata** — single frame at 0.5s; the orchestrator (`render_post.py` / `make_video.py`) writes a `metadata.json` audit log recording `tts_engine='kokoro-82m'`, `captions_engine='faster-whisper-large-v3'`, codecs, durations.

**Fail-loud philosophy:** `run_cmd` raises on any non-zero subprocess exit; zero transcribed words raises; VO overrun raises; dimension mismatch raises.

---

## 9. Templates, the HyperFrames contract & output families

### 9.1 Two output families, 8 templates

| Family | Templates | Output |
|---|---|---|
| **9:16 video** | `diy-style` (default — premium dark explainer), `news-reel` (full-card scene swaps), `tweet-frame` (screenshot on a glowing plinth), `simple-fade` (Ken Burns + fades) | 1080×1920 H.264/AAC MP4 |
| **1:1 / 4:5 / 9:16 carousel** | `carousel-cover` (animated first slide), `carousel-static` (frozen cover), `carousel-slide` (inner content page), `carousel-screenshot` (present a screenshot as-is) | PNG (image media) or MP4 (video media), per ratio |

Plus **grouped multi-slide carousels** via `make_grouped_carousel.py` (themed cover + one slide per clip). A browsable [`docs/template-gallery.html`](../template-gallery.html) shows real renders. Per-template look, inputs, and copy-pasteable YAML live in [`renderer/templates/TEMPLATES.md`](../../renderer/templates/TEMPLATES.md).

### 9.2 The HyperFrames template contract

Every template is one self-contained `renderer/templates/<name>/index.html`:

1. A stage root `<div data-composition-id="<name>" data-width data-height [data-duration]>` — HyperFrames reads canvas size and clip durations from these **static attributes at parse time** (JS cannot change them). This is why `make_carousel.py::stage_cover` **regex-rewrites** `data-width`/`data-height`/`data-duration` before injecting data — a runtime rewrite alone would truncate longer requests.
2. A `<script id="post-data" type="application/json">{…}</script>` block holding example data (so the template renders standalone in a browser / under `npx hyperframes preview`).
3. A boot script that parses `#post-data`, hydrates the DOM, builds a **paused** `gsap.timeline({paused:true})`, and registers it as `window.__timelines["<name>"]`. HyperFrames seeks this paused timeline frame-by-frame (`tl.seek(t)`) for deterministic rendering — it never calls `play()` except under `?preview=1`.

**Data injection** is a literal string splice between the `#post-data` open/close markers (hard-fails if either is missing) — not a templating engine.

> **Injection gotcha:** `make_video.py` **replaces** the template's existing `#post-data` block, whereas `render_post.py` **appends** a second one after `<body>`. Since the template JS reads `getElementById('post-data')` (first match), the appended block is currently inert for `render_post.py` (see §11).

### 9.3 Adding a template

Drop `renderer/templates/<name>/index.html` + `template.yaml`. Orchestrators auto-discover from the directory; `registry.py` exposes it to the TUI picker — **no Python changes**. The project rule [`.claude/rules/templates.md`](../../.claude/rules/templates.md) mandates updating `TEMPLATES.md` (with a YAML example) and adding the `template.yaml` sidecar.

> **Ratio gotcha:** YAML parses unquoted `9:16`/`4:5`/`1:1` as sexagesimal integers, so `template.yaml` `ratios:` must use canonical names (`square`/`portrait`/`vertical`) or aliases (`story`/`reel`); colon-forms are CLI-only.

---

## 10. The legacy batch pipeline (reference)

Real, working, deterministic Python — but a **one-shot** that the live path now only reads from. Kept for the archive it produced and as the substrate for the (uninstalled) slash-command editorial layer.

- **`scripts/ingest.py`** (+ `ingest.sh`): `feedparser` over [`sources.yaml`](../../sources.yaml) tiers → normalized records → `data/raw/<date>.jsonl`. `make_id = sha256(canonical_url)[:32]`. Idempotent per date; per-source try/except; `update_source_health` → `data/source_health.json`. RSSHub (`infra/docker-compose.yml`) backs the X/Twitter routes.
- **`scripts/prefilter.py`**: deterministic, **LLM-free** hard-filter + dedup per [`keywords.yml`](../../keywords.yml) (tier → freshness → keyword gate → exclusion → URL-dedup → title-Jaccard ≥0.85 → score) → top-N → `data/filtered/<date>.json` + `data/layer2/{rejected,run_health}`. **Hard-fails** if `keywords.yml` is missing (a silent default would mass-drop everything).
- **`docs/claude-commands/*.md`**: `/rank-today` → `data/ranked/<date>.json`; `/draft-top-3` → `posts/<date>/<slug>/{script,ranking_meta,source_meta}.json`; `/assemble-queue` → `render_post.py` → `queue/<date>/<slug>/`. These are **prompt docs, not installed commands** (this repo's `.claude/commands/` holds only HyperFrames skill symlinks).

---

## 11. On-disk layout & data contracts

Two **different** id/contract conventions, one per pipeline:

| Path | Written by | Id scheme | Contract |
|---|---|---|---|
| `output/autopilot/<id>/` | live engine (`enrich`/`produce`) | 12-hex (`sha1(url)[:12]`) | `post.json`, `enriched.json`, `*_config.yaml`, `media/`, `slides/`, final media — **no schema** |
| `output/<template>/`, `output/<slug>/` | standalone CLIs | slug / template name | `final.mp4`/`cover.png` + `metadata.json` |
| `data/raw\|filtered\|ranked/<date>.*` | legacy ingest/prefilter/`/rank-today` | 32-hex (`sha256[:32]`) | `schemas/{filtered,ranked}-item.schema.json` |
| `posts/<date>/<slug>/` | `/draft-top-3` | 32-hex `item_id` | `schemas/{script,ranking-meta,source-meta}.schema.json` |
| `queue/<date>/<slug>/` | `render_post.py` | 32-hex | `final.mp4`, `caption.md`, `captions.srt`, `metadata.json` |

> **The five `schemas/*.schema.json` are reference/documentation only — not enforced at runtime.** No code imports `jsonschema`. Validation is hand-rolled in `post_helpers.validate_script` (fuller) and `render_post.load_inputs` (a 15-field subset) — and they can drift from each other and from the schemas. Live data already carries fields (`status`, `judge_findings`) that the schemas' `additionalProperties:false` would reject.

---

## 12. Cross-cutting design principles

- **Fail-open / never-empty discovery.** A failed scrape returns `[]`; the relevance judge degrades API → CLI → neutral keep-all; one item's `produce` exception flips only that item to `error` and the batch continues. Quality degrades; the run never crashes.
- **Fail-safe kill switch.** The niche filter defaults **off** when `channel.yaml` is absent/malformed — the opposite default from the fail-open judge, and deliberately so.
- **Subprocess isolation for renders.** The engine talks to renderers only by shelling out to `.venv/bin/python scripts/<orchestrator>.py`, streaming stdout through `report()`. This is also what makes per-item cancellation (`SIGTERM` the child) clean.
- **Lazy heavy imports.** Playwright, Kokoro, faster-whisper, PIL, and the Anthropic SDK are imported *inside* functions so the modules import (and unit-test) without a browser/model installed.
- **Single model id source of truth** (`RANK_MODEL`) — mostly (see grouping caveat below).

---

## 13. Known in-code inconsistencies (good first issues)

These are real and were found while documenting; none break the pipeline:

1. **`grouping.py` model drift** — hardcodes `"claude-sonnet-4-20250514"` instead of reusing `ranking.RANK_MODEL` (`"claude-sonnet-4-5"`).
2. **`render_post.py` post-data append vs replace** — it appends a *second* `#post-data` block after `<body>`; the template reads the first match, so the appended payload is inert. `make_video.py` correctly replaces.
3. **`audio_helpers.py` is dead code** for the render path — nothing imports it; `render_post.py` and `make_video.py` inline their own `pick_music`. It also keys license lookups on `'filename'` while the live path and the actual `license.json` use `'file'`.
4. **Music library is empty** — all `assets/music/<mood>/` folders hold only `.gitkeep`; `license.json` has one `PLACEHOLDER` row. So `pick_music` returns `None` and `carousel-cover` auto-downgrades to static. License is **warn-only** in the live path (despite `audio_helpers` documenting a hard gate).
5. **`voice/examples/` few-shots are unused** — only `voice.md` is inlined into the draft prompt.
6. **`README.md` Chrome-cookie troubleshooting note is stale** — Chrome is no longer tried (Safari→Firefox→none); the "click Always Allow" advice no longer matches the code.

---

## 14. Relationship to the original design (`architecture.md`)

The original 2026-06-06 design was a **6-layer, VPS-hosted, Notion-backed, scheduled** system. The build kept the *spirit* (cost-optimized, manual-posting, policy-aware, original-commentary-on-every-post) but replaced almost every concrete tool:

| Concern | Original design (`architecture.md`) | As built |
|---|---|---|
| Renderer | Remotion (React/CSS-in-video) | **HyperFrames** (HTML + GSAP, headless Chrome) |
| TTS | ElevenLabs Starter ($5/mo) | **Kokoro-82M** (local, free) |
| Human surface / queue | Notion DB + Telegram digest + Cloudflare R2 | **Textual TUI** + local files |
| Compute | Hetzner CPX11 VPS + cron | **Local Mac**, on-demand |
| Ingestion | 30+ feeds via RSSHub/X on a cron | **Reddit/Playwright scrape** + pasted URLs + on-disk RSS |
| Filter/rank | n8n: SQL + MiniLM + Haiku + Notion gate | **Code hard-filter + Sonnet niche judge**; manual select |
| LLM split | Sonnet draft / Haiku rank / Haiku judge + caching | **Sonnet 4.5 everywhere**, API→CLI→fallback |
| Orchestrator | a single `pipeline.py` | `autopilot.py` + `engine.py` + `render_post.py` |
| Cost | ~$11–22/mo | **$0/mo** |

The ADRs in `architecture.md` §7 remain worth reading as design rationale (especially ADR-007, mandatory original commentary — still the editorial north star). Everything operational, read here.

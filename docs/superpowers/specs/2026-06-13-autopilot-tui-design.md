# Autopilot TUI — Design Spec

**Date:** 2026-06-13
**Status:** Approved (design phase)
**Supersedes:** the interactive `input()`-based flow in `scripts/autopilot.py`

---

## 1. Purpose

Turn the existing content pipeline (discover Reddit/RSS posts → enrich with AI →
render a carousel or video) into a **full-screen terminal UI** with a single
"Start" action, a live batch dashboard, and AI-assisted template selection.

The system must, given **N templates** (extensible by dropping in a folder, no
engine edits), **find the best way to present a post's information** by ranking
the templates and letting the user confirm or override the pick.

### Success criteria

1. One "Start" launches the whole flow; the user is never left guessing where it
   is or whether it has stalled — **full live visibility is a hard requirement.**
2. Adding a new template = create its folder + `index.html` + `template.yaml`.
   No code change to the engine, no registration step.
3. The pipeline pulls candidates from **multiple sources** (Reddit + RSS + a
   pasted URL) into one ranked pool.
4. The user can **queue several** posts and watch them produced in **batch**,
   with **per-item live progress** and stall detection.
5. Template choice is **AI-ranked, user-confirmed** (the user may override, but
   cannot pick a template that would fail to render).
6. The engine remains usable **headless** (`--no-tui`) and is testable without a
   terminal.

### Non-goals (YAGNI)

- Parallel/concurrent production of queue items (sequential only; concurrency is
  a later knob).
- Granular progress inside the Playwright scrape (treated as a timed black box —
  spinner + heartbeat, no percentage).
- A formal event-bus / typed-event protocol (explicitly rejected in favor of a
  single callback — see §3).
- Editing template `index.html` from inside the TUI.

---

## 2. Architecture overview

A clean split between **doing the work** (a headless engine) and **showing the
work** (a Textual UI). They communicate through exactly **one callback**.

```
┌──────────────────────────────────────────────┐
│  TUI (Textual)                                 │
│   • runs each stage in a background worker      │
│   • passes `report` into the engine             │
│   • report() updates an ItemState: (stage, msg, │
│     pct, last_update)                           │
│   • a 1s UI timer checks now - last_update      │
│     → paints normal / "…working" / "⚠ stalled?" │
└───────────────▲────────────────────────────────┘
                │ report(stage, msg, pct)
┌───────────────┴────────────────────────────────┐
│  ENGINE  (pipeline/ package, no terminal code)   │
│   discover(sources, report) → candidates         │
│   enrich(candidate, report) → draft + media       │
│   rank_templates(candidate) → scored list         │
│   produce(candidate, template, report) → out dir  │
└──────────────────────────────────────────────────┘
                │ subprocess / library calls
   ┌────────────┼───────────────┬──────────────┐
   ▼            ▼               ▼              ▼
 Playwright  Claude API   make_carousel.py  make_video.py
 (scrape)    (draft+rank) (subprocess)      (subprocess)
```

### The communication contract (deliberately minimal)

The entire "protocol" is one function the engine calls:

```python
def report(stage: str, message: str, pct: float | None = None) -> None: ...
```

- The engine calls it on every stage start, step, and finish.
- The TUI's `report` updates the active `ItemState` and stamps
  `last_update = monotonic()`. Nothing else.
- The headless path is literally `report = print`.

This single mechanism serves both purposes — **live progress** (message + pct)
and **stall detection** (the timestamp). No event types, no queue, no bus.

### How each stage type uses the one callback

| Stage type | Examples | How it reports |
|---|---|---|
| Controlled | enrich sub-steps, per-slide render | real `report("enrich", "drafting copy…", 0.4)` with pct |
| Black box | Playwright scrape | `report("discover", "scanning r/LocalLLaMA…")` once, then a bare heartbeat every ~2s so the stall timer stays fresh. Spinner, no pct. |
| Subprocess | `make_carousel.py`, `make_video.py` | read child stdout line-by-line, forward each: `report("produce", line)` |

---

## 3. Template selection & plugin system

### 3.1 Registry — adding a template is drop-in

Each template folder gains one machine-readable sidecar next to its
`index.html`:

```
renderer/templates/diy-style/
  index.html          # unchanged HyperFrames composition
  template.yaml        # NEW registry entry
```

```yaml
# renderer/templates/diy-style/template.yaml
name: diy-style
kind: video                  # video | carousel
orchestrator: make_video.py  # which script renders it
ratios: [vertical, portrait]
# what this template is GOOD AT (drives ranking)
fits:
  media: [image, video, none]   # media types it handles well
  text_length: [medium, long]   # short | medium | long
  best_for: "explainer-style breakdowns with a screenshot + narration"
inputs:
  needs_media: false            # can it run with no media?
  needs_tts: true
  multi_slide: false
```

`registry.py` discovers templates by globbing
`renderer/templates/*/template.yaml` at startup. **Add a template = add the
folder + `index.html` + `template.yaml`. Zero engine edits.**

Malformed or missing `template.yaml` → the template is skipped with a logged
warning (never crashes discovery).

### 3.2 Ranking — filter then AI-score

`rank_templates(candidate)` is two-stage, cheap-then-smart:

1. **Hard filter (code, free):** drop templates that *cannot* render this post:
   - wrong `kind` for the chosen format (carousel template when user wants video),
   - `inputs.needs_media: true` but the post has no media and no screenshot,
   - ratio mismatch.
   Filtered templates are shown **greyed with the reason**, so a user override
   can never select something that will fail.

2. **Soft rank (Claude, one call):** survivors + the post's signals (media type,
   text length, has-tweet-screenshot, subreddit, score) are sent to Claude, which
   scores each 0–5 with a one-line rationale. Reuses the `auto_draft.py`
   Anthropic plumbing via a new `rank_templates` tool. **Fallback:** if no
   `ANTHROPIC_API_KEY`, a deterministic rule-of-thumb score derived from the
   `fits` block (overlap of media/text_length with the post).

The engine never hardcodes template names — ranking is entirely registry-driven,
so template #9 becomes rankable the moment its `template.yaml` exists.

---

## 4. TUI screens (Textual)

Five linear screens + a persistent footer showing
`stage ✓/▶/—  ·  detail  ·  ⏱ seconds-since-last-update`.

### Screen 1 — Start / Sources
Toggle sources (Reddit subs, RSS feeds from `sources.yaml`, paste-a-URL) and a
big **▶ START** action.

### Screen 2 — Candidate pool
The unified, deduped, engagement-sorted pool from all enabled sources.
Multi-select (`space`) to build the batch queue; `a` selects all; `↵` queues the
selection. Columns: sel · score · type · source · title.

### Screen 3 — Per-item setup (loops over each queued item)
Per item: a small **format** form (carousel/video, slide count, ratio) **and**
the AI-ranked **template** picker (top pre-selected, `↑↓` override, greyed
templates show their filter reason, `?` shows why). `↵` confirms & queues for
production; `s` skips the item.

*Decision:* format + template are confirmed **per item** (not once for the whole
batch), because the best template depends on the individual post's content.

### Screen 4 — Batch dashboard (the live board)
One row per queued item: status glyph · title · format · current stage · progress
bar/spinner · its own ⏱ timer. Sequential execution — exactly one row is
"▶ active" at a time; others are `done` / `queued` / `error`. `l` toggles a log
pane streaming the active item's forwarded subprocess lines; `c` cancels the
current item; `q` quits.

### Screen 5 — Results
Summary table: each item → output dir, warnings (e.g. "video couldn't download —
used screenshot"), `o` to open an output folder.

---

## 5. Data flow, state & stall detection

### 5.1 Run, end to end

```
START (Screen 1): sources = {reddit_subs, rss_feeds, pasted_url}
  ▼
discover(sources, report)                       worker #0
  • Reddit → Playwright scrape (heartbeat only)
  • RSS    → read the latest existing data/raw/*.jsonl; does NOT
             trigger a fresh ingest (running ingest.py stays the
             user's responsibility — auto-ingest is a future option)
  • URL    → single fetch_post_playwright
  → merged, deduped, engagement-sorted → candidate pool
  ▼
[Screen 2] multi-select → queue = [c1, c2, c3]
  ▼
for each c in queue (SEQUENTIAL, cap 1):
  ├─ rank_templates(c)          report("rank", …)
  ├─ [Screen 3] confirm format + template
  ├─ enrich(c, report)          report("enrich", …)
  │     fetch full post → download media
  │     (flag video-download-failure as a warning) → Claude draft
  └─ produce(c, template, report)
        stage HTML → subprocess(make_*.py) → mux → output/autopilot/<id>/
  ▼
[Screen 5] results
```

**Why sequential:** one item already fans out to Playwright + Claude + ffmpeg.
Running the queue one-at-a-time keeps a single unambiguous "current item" with a
readable log and one clear stall timer — directly serving the visibility
requirement. Concurrency is explicitly deferred.

### 5.2 State — one dataclass per item

```python
@dataclass
class ItemState:
    candidate: dict           # title, url, media type, source…
    format: str | None        # "carousel" | "video"
    template: str | None      # chosen after rank+confirm
    stage: str = "queued"     # queued|rank|enrich|produce|done|error|cancelled
    message: str = ""         # latest report() message
    pct: float | None = None  # latest report() pct, if any
    last_update: float = 0.0  # monotonic time of last report()  ← stall key
    output_dir: str | None = None
    warnings: list[str] = field(default_factory=list)
```

`report()` updates `stage/message/pct` of the active item and stamps
`last_update`. That is its entire side effect.

### 5.3 Stall detection — one timer, one subtraction

A Textual `set_interval(1.0, tick)` on the UI thread; for the active item:

```
idle = monotonic() - item.last_update
idle > 30  → row badge "⚠ stalled? {idle}s"   (red)
idle > 10  → row badge "…working {idle}s"      (amber)
else       → spinner + message                 (normal)
```

Black-box workers heartbeat every ~2s, so a healthy stage keeps `idle` low and a
wedged one lets it climb. **The UI decides "stuck"; the engine never has to.**
Thresholds (30/10s) are constants, easily tuned.

### 5.4 Errors, cancel, warnings

- A stage raises → worker catches → `report(stage="error", msg=str(e))`; item
  flips to `error`; **the batch continues** to the next item. One bad post never
  kills the run.
- **Video-download-failure is a warning, not an error** — enrich proceeds with
  the screenshot fallback (current behavior), surfaced on Screens 4 & 5.
- `c` cancels the active item: terminate its subprocess / signal the worker, mark
  `cancelled`, advance.

---

## 6. File layout

```
scripts/
  autopilot.py            # thin entry: launches TUI; --no-tui = headless (report=print)
  pipeline/               # NEW headless engine (no terminal code)
    __init__.py
    engine.py             # discover/enrich/rank_templates/produce
    sources.py            # reddit | rss | url readers → candidate pool
    registry.py           # glob renderer/templates/*/template.yaml
    ranking.py            # hard filter + Claude soft-rank (+ rule fallback)
    state.py              # ItemState dataclass
  tui/                    # NEW Textual app (only place importing textual)
    app.py                # App + footer + worker wiring + stall timer
    screens/
      start.py
      candidates.py
      setup.py
      dashboard.py
      results.py

renderer/templates/*/template.yaml   # NEW sidecar per template (one per template)

tests/
  test_registry.py
  test_ranking.py
  test_sources.py
  test_engine_headless.py
```

### Reused vs. new

- **Reused as subprocess (unchanged):** `make_carousel.py`, `make_video.py` —
  their stdout is forwarded as progress; internals are not reimported.
- **Reused as library:** `fetch_reddit.py`
  (`fetch_post_playwright`, `download_file`, `download_video_ytdlp`),
  `auto_draft.py` (`draft_from_topic`, plus a new `rank_templates`).
- **Read-only consumer:** `data/raw/*.jsonl` produced by `ingest.py` — the RSS
  source reads it; it never invokes `ingest.py`.
- **Refactored:** the current `scripts/autopilot.py` stage logic moves into the
  engine functions, gaining the `report` parameter; the `input()`-based
  interactive flow is replaced by the TUI (preserved behaviorally behind
  `--no-tui` with `report=print`).

---

## 7. Testing strategy

Everything except Textual rendering is testable without a terminal.

- **Pure logic, no mocks:** `registry` (temp templates dir, incl. malformed
  `template.yaml`), `ranking` hard filter (crafted candidates → assert greyed
  set), `sources` dedup/merge/sort of the pool.
- **Mocked externals:** `engine` end-to-end with `report=print` and
  Playwright/Claude/subprocess stubbed — assert stage order; a thrown stage flips
  one item to `error` while the batch continues; video-download-failure becomes a
  warning, not a failure.
- **Stall timer:** unit-test the `idle → badge` function with synthetic
  timestamps (pure arithmetic, no UI).
- **TUI smoke:** Textual's `Pilot` harness boots the app, presses Start with a
  stubbed engine, asserts the dashboard reaches "done."

---

## 8. Dependencies & docs

- Add `textual` to `requirements.txt` (`pyyaml` already present).
- Extend `.claude/rules/templates.md`: a new template now requires **three**
  artifacts — folder + `index.html`, the `TEMPLATES.md` prose entry (existing
  rule), and the `template.yaml` sidecar (new). Prose for humans, YAML for the
  engine.

---

## 9. Open items for the implementation plan

- Exact `template.yaml` schema validation (which fields are required vs.
  optional) and how strictly to enforce on discovery.
- The `rank_templates` Claude tool's input/output schema (mirror
  `emit_video_draft` style in `auto_draft.py`).
- Backfilling `template.yaml` for the 9 existing templates as part of rollout.
- Mapping each template's `orchestrator` + flags (e.g. carousel `--slide` /
  `--static` / `--screenshot`) so `produce()` builds the right subprocess command.

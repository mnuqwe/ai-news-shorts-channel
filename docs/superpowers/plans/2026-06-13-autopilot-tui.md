# Autopilot TUI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Textual full-screen TUI that, from one "Start", pulls candidate posts from multiple sources (Reddit + RSS + pasted URL), lets the user queue several, AI-ranks the best presentation template (user confirms/overrides), and produces carousels/videos in a live batch dashboard with stall detection.

**Architecture:** A headless engine (`scripts/pipeline/`) does the work and communicates progress through a single `report(stage, message, pct)` callback; a Textual app (`scripts/tui/`) subscribes to that callback, runs heavy stages on background workers, and renders live per-item progress + a stall timer. Templates are plugins discovered by globbing `renderer/templates/*/template.yaml`; ranking is a code hard-filter followed by a Claude soft-rank with a deterministic fallback. The engine is fully usable headless (`--no-tui`, `report=print`) and terminal-free testable.

**Tech Stack:** Python 3.14, Textual 8.2.7, pytest 9.0.3 + pytest-asyncio 1.4.0, PyYAML, Playwright (Reddit scrape), Anthropic SDK (drafting + ranking), the existing `make_carousel.py` / `make_video.py` / `make_simple_video.py` orchestrators (driven as subprocesses), `fetch_reddit.py` + `auto_draft.py` (imported as libraries).

**Spec:** `docs/superpowers/specs/2026-06-13-autopilot-tui-design.md`

---

## How to read this plan

- **Reference first:** the "Canonical Code Contracts" section below is the single source of truth for every shared type, signature, and string. When a task shows code, it already matches these — but if anything ever looks ambiguous, the contracts win.
- **Binding decisions:** the contracts and tasks already fold in a set of global decisions (single `scripts.`-prefixed import root with the repo root on `sys.path`; one test harness owned by Group A; `scripts/autopilot.py` owned by Group F; `AutopilotApp(engine=None, initial_args=None)`; the verified `make_simple_video.py` CLI; the template→orchestrator map; real subprocess cancellation). Do not reintroduce variants.
- **Order:** implement groups A → B → C → D → E → F. Within a group, tasks are numbered and meant to run in order. Groups B–F depend on the Group A test harness (`tests/conftest.py` + `pytest.ini` + `scripts/__init__.py`).
- **Every task is TDD:** write the failing test, run it (see it fail), implement the minimal code, run it (see it pass), commit.

---


# Autopilot TUI — Canonical Code Contracts (Single Source of Truth)

These are the binding cross-cutting interfaces for the Autopilot TUI implementation (spec `docs/superpowers/specs/2026-06-13-autopilot-tui-design.md`). Every name, type, default, and string here is normative — copy verbatim. Where the spec and the codebase disagree, the codebase wins (noted inline). Notably: there are **8** existing templates, not 9.

Conventions assumed across all modules:

```python
from __future__ import annotations
```

All file paths in configs resolve **relative to the generated config file's directory** (matches `make_carousel.py` / `make_video.py` behavior).

---

## 1. Progress callback type alias

The entire engine↔UI protocol. Defined once in `scripts/pipeline/__init__.py` and imported everywhere (engine, sources, ranking, tui).

```python
# scripts/pipeline/__init__.py
from typing import Callable, Optional

# The one and only communication contract between engine and UI.
# stage:   short machine token — one of:
#          "discover" | "rank" | "enrich" | "produce" | "done" | "error"
# message: human-readable detail line (also the forwarded subprocess stdout line)
# pct:     0.0–1.0 fractional progress, or None for indeterminate/black-box stages
Report = Callable[[str, str, Optional[float]], None]
```

Canonical signature the alias describes (the headless default is literally `report = print`, which is assignable to `Report` because `print(stage, message, pct)` accepts these positionally):

```python
def report(stage: str, message: str, pct: float | None = None) -> None: ...
```

Rules (binding):
- `pct` is `None` for black-box (Playwright) and subprocess line-forwarding; a `float` in `[0.0, 1.0]` for controlled sub-steps.
- The engine **never** reads back from `report`; it returns `None`.
- The TUI's implementation updates the active `ItemState` and stamps `last_update = time.monotonic()` — see §2. Nothing else.

---

## 2. `state.py` — `ItemState` and the candidate dict

```python
# scripts/pipeline/state.py
from __future__ import annotations

from dataclasses import dataclass, field


# Stage tokens an item can be in. The first 6 are also valid `report()` stages;
# "queued" and "cancelled" are UI/lifecycle-only and never emitted by report().
STAGES = ("queued", "rank", "enrich", "produce", "done", "error", "cancelled")


@dataclass
class ItemState:
    candidate: dict                  # normalized candidate dict — see "Candidate dict" below
    format: str | None = None        # "carousel" | "video" (confirmed on Screen 3)
    template: str | None = None      # chosen template name after rank + confirm
    stage: str = "queued"            # one of STAGES
    message: str = ""                # latest report() message
    pct: float | None = None         # latest report() pct, if any (0.0–1.0)
    last_update: float = 0.0         # time.monotonic() of last report()  ← stall key
    output_dir: str | None = None    # set on success (str(Path) of produce() result)
    warnings: list[str] = field(default_factory=list)  # non-fatal notices (e.g. video DL fail)
```

> Spec §5.2 shows `candidate` and `format` as required positional fields with no default. To allow `ItemState(candidate=c)` construction at queue time before format is chosen, `format` and `template` default to `None`. `candidate` remains required (no default). This is the binding form.

### The candidate dict (documented key set)

Every source (`reddit`, `rss`, `url`) returns this normalized shape; it is what `ItemState.candidate` holds and what `rank_templates` / `enrich` / `produce` consume. Defined as a `TypedDict` for reference (runtime objects are plain `dict`s):

```python
# scripts/pipeline/state.py (continued)
from typing import TypedDict


class Candidate(TypedDict, total=False):
    # --- identity / provenance ---
    id: str                  # stable id; reddit post id, rss row id, or sha1(url)[:12]
    source: str              # "reddit" | "rss" | "url"
    source_handle: str       # subreddit ("r/LocalLLaMA"), feed handle, or "url"
    url: str                 # canonical permalink / article url (dedup + fetch key)
    # --- content ---
    title: str               # headline / post title (always present, may be "")
    body: str                # selftext / article body / summary ("" if none)
    author: str              # author handle ("" if unknown)
    posted_at: str           # ISO-8601 timestamp string ("" if unknown)
    # --- ranking signals (consumed by ranking.py) ---
    score: int               # engagement score (reddit upvotes / rss .score / 0) — SORT KEY
    num_comments: int        # engagement secondary signal (0 if unknown)
    media_type: str          # "image" | "video" | "none"  — drives hard_filter media check
    media_url: str | None    # downloadable media url, or None
    has_screenshot: bool     # True if a tweet/article screenshot is available/derivable
    text_length: str         # "short" | "medium" | "long" (bucketed from len(body+title))
    tags: list[str]          # topical tags (may be [])
    # --- raw passthrough (source-specific; opaque to engine) ---
    raw: dict                # original source payload (reddit attrs / jsonl row / fetch dict)
```

`text_length` bucketing rule (binding, used by both sources and the ranking fallback):

```python
def bucket_text_length(text: str) -> str:
    n = len(text or "")
    if n < 280:
        return "short"
    if n < 1200:
        return "medium"
    return "long"
```

---

## 3. Pure stall-badge helper

Lives in `scripts/pipeline/state.py` (pure arithmetic, no UI import — unit-testable per spec §7).

```python
# scripts/pipeline/state.py (continued)

# Stall thresholds (seconds). Constants, tunable. (spec §5.3)
STALL_SECONDS = 30.0
WORKING_SECONDS = 10.0


def stall_badge(idle_seconds: float) -> tuple[str, str]:
    """Map idle time (monotonic() - item.last_update) to a (badge_kind, text).

    badge_kind is one of: "stalled" | "working" | "normal"
    Used by the UI to choose row styling (red / amber / normal) and label.
    Pure function — no clock access, no UI; caller passes the elapsed seconds.
    """
    secs = int(idle_seconds)
    if idle_seconds > STALL_SECONDS:
        return ("stalled", f"\u26a0 stalled? {secs}s")   # "⚠ stalled? {n}s"  (red)
    if idle_seconds > WORKING_SECONDS:
        return ("working", f"\u2026working {secs}s")      # "…working {n}s"    (amber)
    return ("normal", "")                                  # spinner + message  (normal)
```

Binding return contract:
- `badge_kind` ∈ `{"stalled", "working", "normal"}` exactly.
- Boundaries are **strict greater-than**: `idle == 30.0` → `"working"`; `idle == 10.0` → `"normal"`.
- `text` is `""` for `"normal"` (the UI shows spinner + `item.message` instead).
- Displayed seconds are floored to `int`.

---

## 4. `registry.py` — `Template` dataclass + `load_templates`

```python
# scripts/pipeline/registry.py
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import yaml

log = logging.getLogger("pipeline.registry")

VALID_KINDS = ("video", "carousel")
VALID_MEDIA = ("image", "video", "none")
VALID_TEXT_LENGTH = ("short", "medium", "long")
VALID_RATIOS = ("square", "portrait", "vertical")  # canonical aliases (1:1/4:5/9:16 normalized in)


@dataclass(frozen=True)
class TemplateFits:
    media: list[str] = field(default_factory=lambda: list(VALID_MEDIA))
    text_length: list[str] = field(default_factory=lambda: list(VALID_TEXT_LENGTH))
    best_for: str = ""


@dataclass(frozen=True)
class TemplateInputs:
    needs_media: bool = False
    needs_tts: bool = False
    multi_slide: bool = False


@dataclass(frozen=True)
class Template:
    name: str                         # MUST equal the folder name
    kind: str                         # "video" | "carousel"
    orchestrator: str                 # "make_video.py" | "make_carousel.py" | "make_simple_video.py"
    ratios: list[str]                 # subset of VALID_RATIOS; [] means "any"
    fits: TemplateFits
    inputs: TemplateInputs
    path: Path                        # the template folder (renderer/templates/<name>/)
    # carousel-kind discriminator: "cover" | "static" | "slide" | "screenshot" | None
    # None for video templates; required for carousel templates so produce() picks the flag.
    carousel_kind: str | None = None


def load_templates(templates_dir: Path) -> list[Template]:
    """Discover templates by globbing <templates_dir>/*/template.yaml.

    - Each valid template.yaml -> one Template.
    - Malformed / missing / schema-invalid template.yaml -> skip that template,
      log a warning, NEVER raise. (spec §3.1)
    - `name` defaults to the folder name; if present in YAML it MUST match the
      folder name (mismatch -> skip with warning).
    - Returned list is sorted by `name` for deterministic ordering.
    """
    ...
```

`template.yaml` schema (mirrors spec §3.1) and validation rules (binding):

| Field | Required | Type | Validation → skip-with-warning if… |
|---|---|---|---|
| `name` | optional | str | present and ≠ folder name |
| `kind` | **required** | str | not in `VALID_KINDS` |
| `orchestrator` | **required** | str | not one of the three known scripts |
| `ratios` | optional | list[str] | default `[]` (any); unknown ratio tokens dropped (warn, don't skip) |
| `fits.media` | optional | list[str] | default `["image","video","none"]`; unknown values dropped |
| `fits.text_length` | optional | list[str] | default all three |
| `fits.best_for` | optional | str | default `""` |
| `inputs.needs_media` | optional | bool | default `False` |
| `inputs.needs_tts` | optional | bool | default `False` |
| `inputs.multi_slide` | optional | bool | default `False` |
| `carousel_kind` | required iff `kind == "carousel"` | str | carousel without it, or value not in `{cover,static,slide,screenshot}` → skip |

Malformed handling (exact behavior):
```python
try:
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
except (yaml.YAMLError, OSError) as e:
    log.warning("skipping %s: unreadable/invalid YAML: %s", yaml_path, e)
    continue
if not isinstance(data, dict):
    log.warning("skipping %s: top-level YAML is not a mapping", yaml_path)
    continue
# ...required-field / enum checks; any failure -> log.warning(...) + continue
```

---

## 5. `sources.py` — candidate dict + discover + per-source readers

```python
# scripts/pipeline/sources.py
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from . import Report  # the callback alias

log = logging.getLogger("pipeline.sources")


def discover(sources: dict, report: Report) -> list[dict]:
    """Pull candidates from all enabled sources into one ranked pool.

    sources schema (from Screen 1):
        {
          "reddit_subs": list[str],   # e.g. ["r/LocalLLaMA", "r/singularity"]; [] = skip
          "rss_feeds":   bool,        # True = read latest data/raw/*.jsonl (NO fresh ingest)
          "pasted_url":  str | None,  # single URL to fetch, or None
        }

    Behavior:
      - reddit -> read_reddit(subs, report)   (Playwright; heartbeat-only, pct=None)
      - rss    -> read_rss(report)            (read newest data/raw/<date>.jsonl, read-only)
      - url    -> read_url(url, report)       (single fetch_post_playwright)
      - merge all, DEDUP by `url` (fallback `id`), keep highest-`score` on collision,
        SORT DESCENDING by engagement key, return the pool.

    report() is called: ("discover", "scanning r/LocalLLaMA…", None) on each source
    start, bare heartbeats (~every 2s) during Playwright, and a final
    ("discover", "found N candidates", 1.0).
    """
    ...


def read_reddit(subreddits: list[str], report: Report) -> list[dict]:
    """Playwright scrape of each subreddit -> list[candidate]. Black-box stage:
    one report() per sub + ~2s heartbeats; pct stays None. (mirrors current
    autopilot.discover_posts shreddit-post extraction)."""
    ...


def read_rss(report: Report) -> list[dict]:
    """Read the NEWEST existing data/raw/<YYYY-MM-DD>.jsonl (one JSON object per
    line) and normalize each row to a candidate. Does NOT run ingest.py. Returns
    [] if no jsonl files exist."""
    ...


def read_url(url: str, report: Report) -> list[dict]:
    """Single fetch_reddit.fetch_post_playwright(url) -> [candidate] (length 0 or 1).
    Pops `_screenshot_bytes` from the fetch dict before normalizing."""
    ...
```

Binding helper-level contracts:

```python
# Dedup key (primary), used to collapse the merged pool:
def dedup_key(c: dict) -> str:
    return c.get("url") or c.get("id") or ""

# Engagement sort key (DESCENDING). Primary: score; tiebreak: num_comments.
def engagement_key(c: dict) -> tuple[int, int]:
    return (int(c.get("score") or 0), int(c.get("num_comments") or 0))

# Stable id when a source lacks one:
def fallback_id(url: str) -> str:
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
```

- **Dedup:** group by `dedup_key`; on collision keep the candidate with the higher `engagement_key`. Empty-string keys are never merged together (each kept).
- **Sort:** `pool.sort(key=engagement_key, reverse=True)`.
- Source-specific normalization (binding mapping into the §2 candidate dict):
  - **reddit** (`fetch_post_playwright` / shreddit attrs): `score`←upvotes, `num_comments`←`num_comments`, `media_type`←`"video"` if `is_video` else `"image"` if `media_url`/gallery else `"none"`, `has_screenshot`←`bool(_screenshot_bytes)` (before popping) or post is a tweet/article link, `raw`←full fetch dict (minus `_screenshot_bytes`).
  - **rss** (`data/raw/*.jsonl` row): `id`←`id`, `source`←`"rss"`, `source_handle`←`source_handle`, `url`←`url`, `title`/`body`/`author`/`posted_at` direct, `score`←`score`, `media_type`←`"none"` (override if `raw_payload` carries media), `raw`←the whole jsonl object.
  - **url** (single fetch): `id`←`fallback_id(url)`, `source`←`"url"`, `source_handle`←`"url"`.

---

## 6. `ranking.py` — hard filter, soft rank, RANK tool, fallback

```python
# scripts/pipeline/ranking.py
from __future__ import annotations

import logging
import os
from typing import Any

from . import Report
from .registry import Template

log = logging.getLogger("pipeline.ranking")

RANK_MODEL = "claude-sonnet-4-5-20250514"   # same model id as auto_draft.py


def hard_filter(
    candidate: dict,
    templates: list[Template],
    fmt: str,                      # "carousel" | "video"  (the chosen format)
) -> tuple[list[Template], list[tuple[Template, str]]]:
    """Code-only, free filter. Returns (eligible, rejected).

    rejected is a list of (template, reason) where reason is a short human string
    shown greyed in the UI. A template is rejected if ANY hold:
      - template.kind != fmt
            reason = f"needs {template.kind}, you chose {fmt}"
      - template.inputs.needs_media and candidate media_type == "none"
            and not candidate.has_screenshot
            reason = "needs media; post has none"
      - template.ratios and chosen ratio not in template.ratios   (ratio mismatch)
            reason = f"ratio {ratio} unsupported"
    Eligible templates preserve registry order.
    """
    ...


def rank_templates(
    candidate: dict,
    templates: list[Template],     # pass the ALREADY hard-filtered eligible list
    fmt: str,
    report: Report,
) -> list[dict]:
    """Soft rank. Returns a list of dicts, one per eligible template:
        {"template": str, "score": float, "reason": str}   # score in 0.0–5.0
    Sorted DESCENDING by score (UI pre-selects index 0).

    Path:
      - If ANTHROPIC_API_KEY set: one Anthropic call with RANK_TEMPLATES_TOOL
        (tool_choice forced), read tool_use.input["rankings"].
      - Else (or on any API error): _fallback_scores(...) — deterministic.
    Emits report("rank", "scoring N templates…", None) then
    report("rank", "ranked: <top> (<score>)", 1.0).
    Never raises — API failure degrades to fallback.
    """
    ...
```

RANK tool schema shape (mirrors `EMIT_VIDEO_DRAFT_TOOL` style in `auto_draft.py`):

```python
RANK_TEMPLATES_TOOL: dict[str, Any] = {
    "name": "rank_templates",
    "description": "Score each candidate template 0-5 for how well it presents this post.",
    "input_schema": {
        "type": "object",
        "required": ["rankings"],
        "properties": {
            "rankings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["template", "score", "reason"],
                    "properties": {
                        "template": {"type": "string",
                                     "description": "Template name (must be one of the provided eligible names)."},
                        "score": {"type": "number", "minimum": 0, "maximum": 5,
                                  "description": "Fit score, 0 (poor) to 5 (ideal)."},
                        "reason": {"type": "string",
                                   "description": "One-line rationale, <=15 words."},
                    },
                },
            },
        },
    },
}
```

Anthropic call shape (binding, copy auto_draft pattern):
```python
from anthropic import Anthropic
resp = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"]).messages.create(
    model=RANK_MODEL,
    max_tokens=1024,
    tools=[RANK_TEMPLATES_TOOL],
    tool_choice={"type": "tool", "name": "rank_templates"},
    messages=[{"role": "user", "content": _build_rank_prompt(candidate, templates, fmt)}],
)
tool_use = next(b for b in resp.content if b.type == "tool_use")
rankings = tool_use.input["rankings"]
```

Deterministic fallback scoring rule (binding — used when no key / on error):

```python
def _fallback_scores(candidate: dict, templates: list[Template], fmt: str) -> list[dict]:
    """Rule-of-thumb derived from each template's `fits` block (spec §3.2).

    For each eligible template, score in [0.0, 5.0]:
        media_pt = 2.0 if candidate["media_type"] in template.fits.media else 0.0
        text_pt  = 2.0 if candidate["text_length"] in template.fits.text_length else 0.0
        base_pt  = 1.0                       # eligible-at-all baseline
        score    = media_pt + text_pt + base_pt     # 1.0 .. 5.0
    reason = "rule-of-thumb: media={hit/miss}, text={hit/miss}"
    Sorted DESCENDING by score; stable on registry order for ties.
    """
    ...
```

---

## 7. `engine.py` — discover / enrich / produce

```python
# scripts/pipeline/engine.py
from __future__ import annotations

import logging
import subprocess
from pathlib import Path

from . import Report
from . import sources as _sources
from .ranking import hard_filter, rank_templates
from .registry import Template, load_templates

log = logging.getLogger("pipeline.engine")

REPO_ROOT = Path(__file__).resolve().parents[2]      # .../ai-news-shorts-channel
PYTHON = str(REPO_ROOT / ".venv" / "bin" / "python")
SCRIPTS = REPO_ROOT / "scripts"
TEMPLATES_DIR = REPO_ROOT / "renderer" / "templates"
AUTOPILOT_OUT = REPO_ROOT / "output" / "autopilot"   # output/autopilot/<id>/


def discover(sources: dict, report: Report) -> list[dict]:
    """Thin re-export of sources.discover for a single engine entrypoint."""
    return _sources.discover(sources, report)


def enrich(candidate: dict, fmt: str, report: Report) -> dict:
    """Fetch full post -> download media -> Claude draft. Returns the candidate
    MUTATED/augmented with enrichment, ready for produce(). Added/updated keys:

        candidate["screenshot"]   : str | None   # local path to screenshot
        candidate["media_path"]   : str | None   # downloaded image/video local path
        candidate["draft"]        : dict          # auto_draft.draft_from_topic(...) output
        candidate["warnings"]     : list[str]     # appended-to (video DL failure etc.)

    Stage reporting (controlled, with pct):
        report("enrich", "fetching post…", 0.2)
        report("enrich", "downloading media…", 0.5)   # video DL failure -> WARNING, continue
        report("enrich", "drafting copy…", 0.8)
        report("enrich", "enriched", 1.0)

    Video-download failure is a WARNING not an error: append
    "video couldn't download — used screenshot" to candidate["warnings"] and
    continue with the screenshot fallback. (spec §5.4)
    Uses fetch_reddit.{fetch_post_playwright,download_file,download_video_ytdlp}
    and auto_draft.draft_from_topic.
    """
    ...


def produce(item_or_candidate, template: Template, fmt: str, report: Report) -> Path:
    """Render. Accepts either an ItemState or a candidate dict (reads .candidate
    if an ItemState is passed). Writes a generated config YAML into
    output/autopilot/<id>/, builds the orchestrator command from `template`
    (see mapping below), runs it as a subprocess, forwards each stdout line via
    report("produce", line, None), and returns the output Path.

    Non-zero exit -> raise RuntimeError(f"{orchestrator} exited {code}") so the
    worker flips the item to error. (spec §5.4)
    """
    ...
```

`produce()` command construction (binding):

```python
def _build_command(template: Template, config_path: Path, out_dir: Path,
                   ratio: str | None) -> list[str]:
    base = [PYTHON, str(SCRIPTS / template.orchestrator), "--config", str(config_path)]
    if template.orchestrator == "make_carousel.py":
        base += ["--output", str(out_dir)]
        if template.carousel_kind == "slide":
            base += ["--slide"]
        elif template.carousel_kind == "screenshot":
            base += ["--screenshot"]
        elif template.carousel_kind == "static":
            base += ["--static"]
        # carousel_kind == "cover" -> no kind flag (default)
        if ratio:
            base += ["--ratio", ratio]
    elif template.orchestrator == "make_video.py":
        base += ["--template", template.name, "--output-dir", str(out_dir)]
        # diy-style / news-reel auto-draft by default; --no-draft not used by autopilot
    elif template.orchestrator == "make_simple_video.py":
        # config carries `template: <name>` and screenshot/music; no kind flags
        pass
    return base
```

Subprocess stdout forwarding (binding):
```python
proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, bufsize=1, cwd=str(REPO_ROOT))
for line in proc.stdout:                 # line-buffered
    report("produce", line.rstrip("\n"), None)
code = proc.wait()
if code != 0:
    raise RuntimeError(f"{template.orchestrator} exited {code}")
```

Generated config keys per orchestrator (what `produce` writes before invoking):
- **make_carousel.py:** `slides_dir` (a folder with `01.<ext>` cover media copied from `media_path`/`screenshot`), `music`, `duration` (2–30, default 5), `ratio`, `brand{name,accent_color,logo,handle,verified}`, plus `cover{headline,hook}` for cover/static **or** `slide{body}` for slide. screenshot kind writes no content block.
- **make_video.py:** `topic` (required ← candidate title), `screenshot` (local path or URL), `brand` (registry key — map source→`anthropic|google|openai|meta|_default`), `text`←candidate body, `voice` (default `af_alloy`), `music_mood`, `duration_target` (default 35), `template`, `output_dir`.
- **make_simple_video.py:** `screenshot`, `music`, `duration`, `template`, optional `branding{...}`.

---

## 8. Template → orchestrator + flags mapping (all 8 templates)

Verified against `renderer/templates/TEMPLATES.md` and the orchestrator CLIs. This is the canonical `template.yaml` content to backfill for each of the **8** templates.

| Template | `kind` | `orchestrator` | `carousel_kind` | produce() flags (after `--config`) | `ratios` |
|---|---|---|---|---|---|
| `carousel-cover` | carousel | make_carousel.py | cover | `--output <dir>` `[--ratio R]` | square, portrait, vertical |
| `carousel-static` | carousel | make_carousel.py | static | `--static --output <dir> [--ratio R]` | square, portrait, vertical |
| `carousel-slide` | carousel | make_carousel.py | slide | `--slide --output <dir> [--ratio R]` | square, portrait, vertical |
| `carousel-screenshot` | carousel | make_carousel.py | screenshot | `--screenshot --output <dir> [--ratio R]` | square, portrait, vertical |
| `diy-style` | video | make_video.py | — | `--template diy-style --output-dir <dir>` | vertical |
| `news-reel` | video | make_video.py | — | `--template news-reel --output-dir <dir>` | vertical |
| `simple-fade` | video | make_simple_video.py | — | `--output <dir>` (config carries `template: simple-fade`) | vertical |
| `tweet-frame` | video | make_simple_video.py | — | `--output <dir>` (config carries `template: tweet-frame`) | vertical |

Notes / inferences:
- The four carousel templates are unambiguous — `make_carousel.py` resolves kind from `--screenshot` / `--slide` / `--static` else cover. `carousel-static` is the only one needing `--static` *with* the default (cover) layout.
- `diy-style` / `news-reel` are explicitly driven by `make_video.py --template` (TEMPLATES.md `./make-video --config … --template …`; `--template` accepts `diy-style|news-reel`). Their `index.html` is 1080×1920, hence `ratios: [vertical]`.
- `simple-fade` and `tweet-frame`: **VERIFIED** (DECISIONS D6) — `make_simple_video.py`'s argparse (`scripts/make_simple_video.py:210-219`) is `--config | --screenshot | --music | --duration | --template | --output | --verbose`. It uses `--output` (NOT `--output-dir`) and DOES accept `--template`, and reads `template`/`screenshot`/`music`/`duration` from the config when the flag is absent (`make_simple_video.py:240-243`). `produce()` drives these two via the config `template:` key + `--config`/`--output`; no kind flags.

Example backfilled `template.yaml` (e.g. `renderer/templates/carousel-slide/template.yaml`):

```yaml
name: carousel-slide
kind: carousel
orchestrator: make_carousel.py
carousel_kind: slide
ratios: [square, portrait, vertical]
fits:
  media: [image, video]
  text_length: [short, medium]
  best_for: "swipeable inner content page — short body copy over a media card"
inputs:
  needs_media: true
  needs_tts: false
  multi_slide: true
```

And for a video template (`renderer/templates/diy-style/template.yaml`):

```yaml
name: diy-style
kind: video
orchestrator: make_video.py
ratios: [vertical]
fits:
  media: [image, none]
  text_length: [medium, long]
  best_for: "premium explainer breakdown with a screenshot card + narration"
inputs:
  needs_media: false
  needs_tts: true
  multi_slide: false
```

---

## Cross-module consistency checklist (binding invariants)

1. `Report = Callable[[str, str, Optional[float]], None]` is imported from `scripts.pipeline` everywhere; never re-declared.
2. `report()` stages are exactly: `discover | rank | enrich | produce | done | error`. `queued`/`cancelled` are `ItemState.stage`-only.
3. `fmt` values are exactly `"carousel" | "video"`, matching `Template.kind`.
4. Candidate dict keys are the §2 set; `score` is the engagement sort key, `url` the dedup key.
5. `stall_badge` thresholds (`30.0`/`10.0`) are the single source for stall UI; the UI tick computes `idle = monotonic() - item.last_update`.
6. Ranking scores are floats in `[0.0, 5.0]`; fallback yields `1.0–5.0`.
7. `produce()` returns a `Path`; on subprocess non-zero exit it raises `RuntimeError`; video-download failure in `enrich()` is a `warnings` append, never an exception.
8. Install steps for the implementation plan (not yet installed): `uv pip install --python .venv/bin/python textual pytest`, and add `textual` (runtime) to `requirements.txt`; `pytest` is dev-only (test deps).

Files this contract governs: `scripts/pipeline/{__init__.py, engine.py, sources.py, registry.py, ranking.py, state.py}`, `scripts/tui/**`, `renderer/templates/*/template.yaml` (8), `tests/{test_registry.py, test_ranking.py, test_sources.py, test_engine_headless.py}`, and `scripts/autopilot.py` (thin entry).


---

# Implementation Tasks


## Group A — Dependencies, Template Registry & Test Harness


This group bootstraps the new `scripts/pipeline/` package and the project's single test harness. It: installs the pinned dependencies (`textual`, `pytest`, `pytest-asyncio`) and owns `requirements.txt`; creates the ONE import root for the whole project (repo root on `sys.path`, `scripts.` prefix everywhere, with a real `scripts/__init__.py`); backfills a `template.yaml` sidecar for all **8** existing templates; lands the shared test harness (`tests/__init__.py` + `tests/conftest.py` + `pytest.ini`); implements the `pipeline` package marker plus `registry.py` (the `Template` dataclass + `load_templates` discovery with malformed-YAML skip-with-warning).

All paths are absolute under the repo root `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel`. The Python interpreter is always `.venv/bin/python` (run commands from the repo root). Tests run via `.venv/bin/python -m pytest tests/<file>::<test> -v`.

**Import scheme (binding, per DECISIONS D1/D2 — every group obeys this):** the **repo root** is on `sys.path`, and ALL project imports use the `scripts.` prefix (e.g. `from scripts.pipeline.registry import Template`, `from scripts.pipeline import registry`, `from scripts.fetch_reddit import fetch_post_playwright`). `scripts/__init__.py` is a real (empty) package marker created in this group. There are NO `sys.path.insert(...)` shims inside engine/sources modules and NO repo-root `./conftest.py`.

**Harness ownership (binding, per DECISIONS D2):** Group A creates `tests/__init__.py`, `tests/conftest.py`, `pytest.ini`, and `scripts/__init__.py` exactly ONCE. Groups B–F must NOT create or overwrite these; they reference the Group A harness as a precondition.

**Deps ownership (binding, per DECISIONS D3):** `requirements.txt` is edited by Group A ONLY.

---

### Task A.1: Install pinned deps (textual + pytest + pytest-asyncio) and own requirements.txt

**Files**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/requirements.txt`

Per DECISIONS D3, the verified-installed pins are textual **8.2.7**, pytest **9.0.3**, pytest-asyncio **1.4.0**. This task installs them and writes the canonical D3 requirements block. (Resolves the textual-pin conflict major: only Group A touches `requirements.txt`; Group E may run the install as a no-op precondition but does NOT edit the file.)

Steps:

- [ ] **Step 1: Install all three packages into the venv.** From the repo root run:
  ```bash
  uv pip install --python .venv/bin/python "textual>=8.2.7" "pytest>=9.0.3" "pytest-asyncio>=1.4.0"
  ```
  Expected: all resolve and install (textual pulls in `rich` + `markdown-it-py`; pytest-asyncio pulls in pytest if not already present).

- [ ] **Step 2: Verify the installs import cleanly and meet the pinned floors.** Run:
  ```bash
  .venv/bin/python -c "import textual, pytest, pytest_asyncio; print('textual', textual.__version__); print('pytest', pytest.__version__); print('pytest_asyncio', pytest_asyncio.__version__)"
  ```
  Expected: prints three version strings with no traceback (textual >= 8.2.7, pytest >= 9.0.3, pytest-asyncio >= 1.4.0).

- [ ] **Step 3: Append the canonical D3 Layer-5 dependency block to requirements.txt.** The file currently ends with the line `anthropic>=0.49.0`. Use Edit to match that final line and replace it with the same line followed by the D3 block verbatim:
  ```
  anthropic>=0.49.0

  # Layer 5 (autopilot TUI)
  textual>=8.2.7
  # dev/test
  pytest>=9.0.3
  pytest-asyncio>=1.4.0
  ```
  Note: `textual` is the runtime dep; `pytest`/`pytest-asyncio` are dev/test deps documented in the same block per D3. Do NOT invent a different pin floor — these are the verified-installed versions.

- [ ] **Step 4: Confirm requirements.txt still parses with pip.** Run a dry check that the file is valid:
  ```bash
  .venv/bin/python -m pip install --dry-run -r requirements.txt > /tmp/req_check.log 2>&1; tail -n 5 /tmp/req_check.log
  ```
  Expected: no "Invalid requirement" errors (it will report everything already satisfied).

- [ ] **Step 5: Commit.**
  ```bash
  git add requirements.txt && git commit -m "deps: pin textual 8.2.7 + pytest 9.0.3 + pytest-asyncio 1.4.0 for autopilot TUI"
  ```

---

### Task A.2: Backfill template.yaml for the 4 carousel templates

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/renderer/templates/carousel-cover/template.yaml`
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/renderer/templates/carousel-static/template.yaml`
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/renderer/templates/carousel-slide/template.yaml`
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/renderer/templates/carousel-screenshot/template.yaml`

These four are all driven by `scripts/make_carousel.py` (DECISIONS D7). `carousel_kind` is the discriminator `produce()` uses to pick the CLI flag: `cover` → no flag (default), `static` → `--static`, `slide` → `--slide`, `screenshot` → `--screenshot`. All support `[square, portrait, vertical]` per `renderer/templates/TEMPLATES.md` (the carousel ratio table) and contracts §8.

Steps:

- [ ] **Step 1: Write `carousel-cover/template.yaml`.** Cover slide: needs a cover image, draws its own headline.
  ```yaml
  name: carousel-cover
  kind: carousel
  orchestrator: make_carousel.py
  carousel_kind: cover
  ratios: [square, portrait, vertical]
  fits:
    media: [image, video]
    text_length: [short, medium]
    best_for: "scroll-stopping animated carousel cover — heavy condensed headline over a full-bleed photo"
  inputs:
    needs_media: true
    needs_tts: false
    multi_slide: true
  ```

- [ ] **Step 2: Write `carousel-static/template.yaml`.** Frozen sibling of cover; same layout, no animation.
  ```yaml
  name: carousel-static
  kind: carousel
  orchestrator: make_carousel.py
  carousel_kind: static
  ratios: [square, portrait, vertical]
  fits:
    media: [image, video]
    text_length: [short, medium]
    best_for: "frozen carousel cover — identical layout to carousel-cover with no motion"
  inputs:
    needs_media: true
    needs_tts: false
    multi_slide: true
  ```

- [ ] **Step 3: Write `carousel-slide/template.yaml`.** Inner swipeable content page: body copy + a rounded media card.
  ```yaml
  name: carousel-slide
  kind: carousel
  orchestrator: make_carousel.py
  carousel_kind: slide
  ratios: [square, portrait, vertical]
  fits:
    media: [image, video]
    text_length: [short, medium]
    best_for: "swipeable inner content page — short body copy over a media card"
  inputs:
    needs_media: true
    needs_tts: false
    multi_slide: true
  ```

- [ ] **Step 4: Write `carousel-screenshot/template.yaml`.** Presents a supplied screenshot as-is; the template draws no text of its own, so it needs a screenshot.
  ```yaml
  name: carousel-screenshot
  kind: carousel
  orchestrator: make_carousel.py
  carousel_kind: screenshot
  ratios: [square, portrait, vertical]
  fits:
    media: [image, video]
    text_length: [short, medium, long]
    best_for: "present a tweet/article/post screenshot as-is, framed and branded"
  inputs:
    needs_media: true
    needs_tts: false
    multi_slide: true
  ```

- [ ] **Step 5: Sanity-check all four parse as YAML mappings.** Run:
  ```bash
  .venv/bin/python -c "import yaml,glob; [print(p, type(yaml.safe_load(open(p))).__name__) for p in sorted(glob.glob('renderer/templates/carousel-*/template.yaml'))]"
  ```
  Expected: 4 lines, each ending in `dict`.

- [ ] **Step 6: Commit.**
  ```bash
  git add renderer/templates/carousel-*/template.yaml && git commit -m "templates: backfill template.yaml for 4 carousel templates"
  ```

---

### Task A.3: Backfill template.yaml for the 4 video templates

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/renderer/templates/diy-style/template.yaml`
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/renderer/templates/news-reel/template.yaml`
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/renderer/templates/simple-fade/template.yaml`
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/renderer/templates/tweet-frame/template.yaml`

`diy-style` / `news-reel` are driven by `scripts/make_video.py --template <name>` (TTS + auto-draft, per TEMPLATES.md and DECISIONS D7). `simple-fade` / `tweet-frame` are driven by `scripts/make_simple_video.py` with `template: <name>` in the config (no TTS, no auto-draft). All four `index.html` are 1080×1920, so `ratios: [vertical]`.

**Verified `make_simple_video.py` CLI (DECISIONS D6 — resolves the contracts §8 [VERIFY] marker):** its argparse at `scripts/make_simple_video.py:210-219` is `--config | --screenshot | --music | --duration | --template | --output | --verbose`. It DOES accept `--template` (and uses `--output`, not `--output-dir`), and it reads `template` / `screenshot` / `music` / `duration` from the config when the corresponding flag is absent (`scripts/make_simple_video.py:240-243`). Contracts §8's "no --template flag" note is stale. Per D7, Group D's `produce()` intentionally drives the simple-video pair via the config `template:` key + `--config`/`--output` flags (it omits `--template` because the config carries it); this is a deliberate choice, not a CLI limitation. The `template.yaml` `orchestrator` field below is the canonical record.

Steps:

- [ ] **Step 1: Write `diy-style/template.yaml`.** Premium explainer; auto-draft + Kokoro TTS, screenshot card.
  ```yaml
  name: diy-style
  kind: video
  orchestrator: make_video.py
  ratios: [vertical]
  fits:
    media: [image, none]
    text_length: [medium, long]
    best_for: "premium explainer breakdown with a screenshot card + narration"
  inputs:
    needs_media: false
    needs_tts: true
    multi_slide: false
  ```

- [ ] **Step 2: Write `news-reel/template.yaml`.** Full-card scene swaps with voiceover + word-by-word captions.
  ```yaml
  name: news-reel
  kind: video
  orchestrator: make_video.py
  ratios: [vertical]
  fits:
    media: [image, none]
    text_length: [medium, long]
    best_for: "AI news short — full-card scene swaps with voiceover and word-by-word captions"
  inputs:
    needs_media: false
    needs_tts: true
    multi_slide: false
  ```

- [ ] **Step 3: Write `simple-fade/template.yaml`.** Minimal: screenshot fades in with Ken Burns, music bed, no TTS. Requires a screenshot.
  ```yaml
  name: simple-fade
  kind: video
  orchestrator: make_simple_video.py
  ratios: [vertical]
  fits:
    media: [image]
    text_length: [short, medium, long]
    best_for: "minimal screenshot fade-in with Ken Burns drift and a music bed"
  inputs:
    needs_media: true
    needs_tts: false
    multi_slide: false
  ```

- [ ] **Step 4: Write `tweet-frame/template.yaml`.** Screenshot presented as a gallery exhibit with accent glow. Requires a screenshot.
  ```yaml
  name: tweet-frame
  kind: video
  orchestrator: make_simple_video.py
  ratios: [vertical]
  fits:
    media: [image]
    text_length: [short, medium, long]
    best_for: "present a single screenshot as a polished gallery exhibit with an accent glow"
  inputs:
    needs_media: true
    needs_tts: false
    multi_slide: false
  ```

- [ ] **Step 5: Confirm all 8 templates now have a sidecar and each is a YAML mapping.** Run:
  ```bash
  .venv/bin/python -c "import glob; ps=sorted(glob.glob('renderer/templates/*/template.yaml')); print(len(ps)); [print(p) for p in ps]"
  ```
  Expected: first line is `8`, followed by all 8 paths (carousel-cover, carousel-screenshot, carousel-slide, carousel-static, diy-style, news-reel, simple-fade, tweet-frame).

- [ ] **Step 6: Commit.**
  ```bash
  git add renderer/templates/diy-style/template.yaml renderer/templates/news-reel/template.yaml renderer/templates/simple-fade/template.yaml renderer/templates/tweet-frame/template.yaml && git commit -m "templates: backfill template.yaml for 4 video templates"
  ```

---

### Task A.4: Create the project import root + shared test harness (scripts package, conftest, pytest.ini)

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/__init__.py`
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/__init__.py`
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/conftest.py`
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/pytest.ini`

This is the ONE foundational harness the whole project depends on (DECISIONS D1/D2; resolves critic blocker #1 and the duplicate-conftest/`__init__` major). It establishes a single import root: the **repo root** on `sys.path`, `scripts` as a real package, and the `scripts.` prefix everywhere. Groups B–F must NOT re-create any of these files — they state "Requires the Group A test harness (repo root on sys.path, `scripts.` prefix)." There is NO repo-root `./conftest.py`.

Steps:

- [ ] **Step 1: Create the `scripts` package marker.** Per D1, `scripts` must be a real package so `from scripts.pipeline import ...` and `from scripts.fetch_reddit import ...` resolve to a single module object (so `monkeypatch.setattr(engine, "fetch_post_playwright", ...)` patches the same function `sources` uses). Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/__init__.py` as an empty file (zero bytes):
  ```python
  ```

- [ ] **Step 2: Create the tests package marker.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/__init__.py` as an empty file (zero bytes) so `tests/` is a package and pytest's import mode is unambiguous:
  ```python
  ```

- [ ] **Step 3: Write the conftest that puts the repo root on `sys.path`.** Create `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/conftest.py` with EXACTLY the DECISIONS D2 body:
  ```python
  # tests/conftest.py
  import sys
  from pathlib import Path

  REPO_ROOT = Path(__file__).resolve().parent.parent
  if str(REPO_ROOT) not in sys.path:
      sys.path.insert(0, str(REPO_ROOT))
  ```

- [ ] **Step 4: Write `pytest.ini` at the repo root.** Create `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/pytest.ini` with EXACTLY the DECISIONS D2 body (`asyncio_mode = auto` so Group E/F async TUI tests collect without per-test decorators):
  ```ini
  [pytest]
  asyncio_mode = auto
  testpaths = tests
  ```

- [ ] **Step 5: Prove pytest collects with zero tests (harness sane).** Run:
  ```bash
  .venv/bin/python -m pytest tests/ -q
  ```
  Expected: pytest exits reporting "no tests ran" (exit code 5) with no import/collection errors and no `asyncio_mode` warnings. That confirms the conftest + pytest.ini load.

- [ ] **Step 6: Prove the `scripts.` import root resolves.** Run:
  ```bash
  .venv/bin/python -c "import sys; from pathlib import Path; sys.path.insert(0, str(Path('.').resolve())); import scripts; print('scripts pkg OK at', scripts.__file__)"
  ```
  Expected: prints `scripts pkg OK at .../scripts/__init__.py` with no traceback (confirms `scripts` is a real package on the repo-root path).

- [ ] **Step 7: Commit.**
  ```bash
  git add scripts/__init__.py tests/__init__.py tests/conftest.py pytest.ini && git commit -m "test harness: scripts package + tests/conftest repo-root shim + pytest.ini (single import root)"
  ```

---

### Task A.5: Create the pipeline package + Report alias (failing import test first)

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/__init__.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_registry.py`

TDD: write a test that imports the package and asserts the `Report` alias exists, watch it fail (no package yet), then create the package. The `Report` callback alias is the single engine↔UI communication contract (contracts §1).

Steps:

- [ ] **Step 1: Write the failing import test.** Create `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_registry.py` with just the package-import test for now:
  ```python
  """Tests for scripts.pipeline package + registry.load_templates."""
  from __future__ import annotations

  from pathlib import Path


  def test_pipeline_package_exports_report_alias():
      import scripts.pipeline as pipeline

      # The Report callback alias is the one communication contract.
      assert hasattr(pipeline, "Report")
  ```

- [ ] **Step 2: Run it — expect FAIL (ModuleNotFoundError).**
  ```bash
  .venv/bin/python -m pytest tests/test_registry.py::test_pipeline_package_exports_report_alias -v
  ```
  Expected: FAILS with `ModuleNotFoundError: No module named 'scripts.pipeline'`.

- [ ] **Step 3: Create the package `__init__.py` with the `Report` alias.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/__init__.py` (matches contracts §1 verbatim):
  ```python
  """Autopilot pipeline package — engine, sources, ranking, registry, state.

  Defines the single engine<->UI communication contract: the Report callback.
  """
  from __future__ import annotations

  from typing import Callable, Optional

  # The one and only communication contract between engine and UI.
  # stage:   short machine token — one of:
  #          "discover" | "rank" | "enrich" | "produce" | "done" | "error"
  # message: human-readable detail line (also the forwarded subprocess stdout line)
  # pct:     0.0-1.0 fractional progress, or None for indeterminate/black-box stages
  Report = Callable[[str, str, Optional[float]], None]

  __all__ = ["Report"]
  ```

- [ ] **Step 4: Run it — expect PASS.**
  ```bash
  .venv/bin/python -m pytest tests/test_registry.py::test_pipeline_package_exports_report_alias -v
  ```
  Expected: 1 passed.

- [ ] **Step 5: Commit.**
  ```bash
  git add scripts/pipeline/__init__.py tests/test_registry.py && git commit -m "pipeline: add package marker + Report callback alias"
  ```

---

### Task A.6: registry.py — Template dataclasses + load_templates happy path

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/registry.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_registry.py` (extend)

This task implements the full `Template` / `TemplateFits` / `TemplateInputs` dataclasses and `load_templates`, then verifies discovery against a `tmp_path` with one valid `template.yaml`. Names/types match contracts §4 exactly.

Steps:

- [ ] **Step 1: Add happy-path + defaults discovery tests.** Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_registry.py`:
  ```python
  def _write_template(dir_path: Path, name: str, body: str) -> None:
      d = dir_path / name
      d.mkdir(parents=True, exist_ok=True)
      (d / "template.yaml").write_text(body, encoding="utf-8")


  def test_load_templates_happy_path(tmp_path):
      from scripts.pipeline.registry import Template, load_templates

      _write_template(
          tmp_path,
          "carousel-slide",
          """
  name: carousel-slide
  kind: carousel
  orchestrator: make_carousel.py
  carousel_kind: slide
  ratios: [square, portrait, vertical]
  fits:
    media: [image, video]
    text_length: [short, medium]
    best_for: "swipeable inner content page"
  inputs:
    needs_media: true
    needs_tts: false
    multi_slide: true
  """,
      )

      templates = load_templates(tmp_path)

      assert len(templates) == 1
      t = templates[0]
      assert isinstance(t, Template)
      assert t.name == "carousel-slide"
      assert t.kind == "carousel"
      assert t.orchestrator == "make_carousel.py"
      assert t.carousel_kind == "slide"
      assert t.ratios == ["square", "portrait", "vertical"]
      assert t.fits.media == ["image", "video"]
      assert t.fits.text_length == ["short", "medium"]
      assert t.fits.best_for == "swipeable inner content page"
      assert t.inputs.needs_media is True
      assert t.inputs.needs_tts is False
      assert t.inputs.multi_slide is True
      assert t.path == tmp_path / "carousel-slide"


  def test_load_templates_defaults_when_optional_fields_absent(tmp_path):
      from scripts.pipeline.registry import load_templates

      _write_template(
          tmp_path,
          "diy-style",
          """
  kind: video
  orchestrator: make_video.py
  """,
      )

      templates = load_templates(tmp_path)

      assert len(templates) == 1
      t = templates[0]
      # name defaults to the folder name when YAML omits it
      assert t.name == "diy-style"
      assert t.carousel_kind is None
      # ratios default to [] ("any")
      assert t.ratios == []
      # fits defaults: all media, all text lengths, empty best_for
      assert t.fits.media == ["image", "video", "none"]
      assert t.fits.text_length == ["short", "medium", "long"]
      assert t.fits.best_for == ""
      # inputs default to all False
      assert t.inputs.needs_media is False
      assert t.inputs.needs_tts is False
      assert t.inputs.multi_slide is False
  ```

- [ ] **Step 2: Run — expect FAIL (no registry module).**
  ```bash
  .venv/bin/python -m pytest tests/test_registry.py::test_load_templates_happy_path tests/test_registry.py::test_load_templates_defaults_when_optional_fields_absent -v
  ```
  Expected: both FAIL with `ModuleNotFoundError: No module named 'scripts.pipeline.registry'`.

- [ ] **Step 3: Implement `scripts/pipeline/registry.py`.** Write the full module:
  ```python
  """Template registry: discover renderer/templates/*/template.yaml sidecars.

  load_templates() globs <templates_dir>/*/template.yaml, validates each against
  the template.yaml schema, and returns Template objects sorted by name.
  Malformed / schema-invalid sidecars are skipped with a logged warning — never
  raised — so one bad template can't break the whole pipeline.
  """
  from __future__ import annotations

  import logging
  from dataclasses import dataclass, field
  from pathlib import Path

  import yaml

  log = logging.getLogger("pipeline.registry")

  VALID_KINDS = ("video", "carousel")
  VALID_MEDIA = ("image", "video", "none")
  VALID_TEXT_LENGTH = ("short", "medium", "long")
  VALID_RATIOS = ("square", "portrait", "vertical")  # canonical aliases
  VALID_ORCHESTRATORS = ("make_video.py", "make_carousel.py", "make_simple_video.py")
  VALID_CAROUSEL_KINDS = ("cover", "static", "slide", "screenshot")

  # 9:16/4:5/1:1 style tokens normalized to the canonical ratio names.
  _RATIO_ALIASES = {
      "square": "square", "1:1": "square",
      "portrait": "portrait", "4:5": "portrait",
      "vertical": "vertical", "9:16": "vertical", "story": "vertical", "reel": "vertical",
  }


  @dataclass(frozen=True)
  class TemplateFits:
      media: list[str] = field(default_factory=lambda: list(VALID_MEDIA))
      text_length: list[str] = field(default_factory=lambda: list(VALID_TEXT_LENGTH))
      best_for: str = ""


  @dataclass(frozen=True)
  class TemplateInputs:
      needs_media: bool = False
      needs_tts: bool = False
      multi_slide: bool = False


  @dataclass(frozen=True)
  class Template:
      name: str                         # MUST equal the folder name
      kind: str                         # "video" | "carousel"
      orchestrator: str                 # one of VALID_ORCHESTRATORS
      ratios: list[str]                 # subset of VALID_RATIOS; [] means "any"
      fits: TemplateFits
      inputs: TemplateInputs
      path: Path                        # the template folder (renderer/templates/<name>/)
      carousel_kind: str | None = None  # "cover"|"static"|"slide"|"screenshot"|None


  def _filter_known(values, allowed, yaml_path, label):
      """Keep only allowed tokens; warn (don't skip) on unknowns."""
      kept = []
      for v in values:
          if v in allowed:
              kept.append(v)
          else:
              log.warning("%s: dropping unknown %s value %r", yaml_path, label, v)
      return kept


  def _parse_template(yaml_path: Path) -> Template | None:
      """Parse one template.yaml -> Template, or None (logged) if invalid."""
      folder = yaml_path.parent
      folder_name = folder.name
      try:
          data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
      except (yaml.YAMLError, OSError) as e:
          log.warning("skipping %s: unreadable/invalid YAML: %s", yaml_path, e)
          return None
      if not isinstance(data, dict):
          log.warning("skipping %s: top-level YAML is not a mapping", yaml_path)
          return None

      # name: defaults to folder name; if present it MUST match.
      name = data.get("name", folder_name)
      if name != folder_name:
          log.warning("skipping %s: name %r != folder %r", yaml_path, name, folder_name)
          return None

      # kind (required)
      kind = data.get("kind")
      if kind not in VALID_KINDS:
          log.warning("skipping %s: invalid/missing kind %r", yaml_path, kind)
          return None

      # orchestrator (required)
      orchestrator = data.get("orchestrator")
      if orchestrator not in VALID_ORCHESTRATORS:
          log.warning("skipping %s: invalid/missing orchestrator %r", yaml_path, orchestrator)
          return None

      # carousel_kind: required iff carousel; must be valid.
      carousel_kind = data.get("carousel_kind")
      if kind == "carousel":
          if carousel_kind not in VALID_CAROUSEL_KINDS:
              log.warning("skipping %s: carousel needs valid carousel_kind, got %r",
                          yaml_path, carousel_kind)
              return None
      else:
          carousel_kind = None  # ignore any value on video templates

      # ratios: optional list; normalize aliases, drop unknowns (warn, don't skip).
      raw_ratios = data.get("ratios") or []
      if not isinstance(raw_ratios, list):
          log.warning("%s: ratios is not a list; treating as [] (any)", yaml_path)
          raw_ratios = []
      ratios = []
      for r in raw_ratios:
          canon = _RATIO_ALIASES.get(r)
          if canon is None:
              log.warning("%s: dropping unknown ratio value %r", yaml_path, r)
          elif canon not in ratios:
              ratios.append(canon)

      # fits block (optional, with defaults)
      fits_raw = data.get("fits") or {}
      if not isinstance(fits_raw, dict):
          log.warning("%s: fits is not a mapping; using defaults", yaml_path)
          fits_raw = {}
      media = fits_raw.get("media")
      media = (_filter_known(media, VALID_MEDIA, yaml_path, "fits.media")
               if isinstance(media, list) else list(VALID_MEDIA))
      text_length = fits_raw.get("text_length")
      text_length = (_filter_known(text_length, VALID_TEXT_LENGTH, yaml_path, "fits.text_length")
                     if isinstance(text_length, list) else list(VALID_TEXT_LENGTH))
      best_for = fits_raw.get("best_for", "")
      if not isinstance(best_for, str):
          best_for = ""
      fits = TemplateFits(media=media, text_length=text_length, best_for=best_for)

      # inputs block (optional, with defaults)
      inputs_raw = data.get("inputs") or {}
      if not isinstance(inputs_raw, dict):
          log.warning("%s: inputs is not a mapping; using defaults", yaml_path)
          inputs_raw = {}
      inputs = TemplateInputs(
          needs_media=bool(inputs_raw.get("needs_media", False)),
          needs_tts=bool(inputs_raw.get("needs_tts", False)),
          multi_slide=bool(inputs_raw.get("multi_slide", False)),
      )

      return Template(
          name=folder_name,
          kind=kind,
          orchestrator=orchestrator,
          ratios=ratios,
          fits=fits,
          inputs=inputs,
          path=folder,
          carousel_kind=carousel_kind,
      )


  def load_templates(templates_dir: Path) -> list[Template]:
      """Discover templates by globbing <templates_dir>/*/template.yaml.

      Each valid sidecar -> one Template. Malformed/missing/schema-invalid sidecars
      are skipped with a logged warning (never raised). Result is sorted by name.
      """
      templates_dir = Path(templates_dir)
      out: list[Template] = []
      for yaml_path in sorted(templates_dir.glob("*/template.yaml")):
          t = _parse_template(yaml_path)
          if t is not None:
              out.append(t)
      out.sort(key=lambda t: t.name)
      return out
  ```

- [ ] **Step 4: Run — expect PASS.**
  ```bash
  .venv/bin/python -m pytest tests/test_registry.py::test_load_templates_happy_path tests/test_registry.py::test_load_templates_defaults_when_optional_fields_absent -v
  ```
  Expected: 2 passed.

- [ ] **Step 5: Commit.**
  ```bash
  git add scripts/pipeline/registry.py tests/test_registry.py && git commit -m "registry: Template dataclasses + load_templates discovery (happy path)"
  ```

---

### Task A.7: registry.py — malformed-YAML skip-with-warning coverage

**Files**
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_registry.py` (extend)

`load_templates` must never raise on a bad sidecar — it skips and logs (contracts §4). This task adds tests that exercise every skip path: unparseable YAML, non-mapping top-level, name≠folder, bad/missing `kind`, bad/missing `orchestrator`, carousel missing `carousel_kind`. The implementation from Task A.6 already handles these — these tests lock the behavior in.

Steps:

- [ ] **Step 1: Add the skip-with-warning tests.** Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_registry.py`:
  ```python
  def test_load_templates_skips_unparseable_yaml(tmp_path, caplog):
      from scripts.pipeline.registry import load_templates

      # ": :" + unclosed bracket is not valid YAML.
      _write_template(tmp_path, "broken", "kind: [unterminated\n  : :\n")

      with caplog.at_level("WARNING", logger="pipeline.registry"):
          templates = load_templates(tmp_path)

      assert templates == []
      assert any("skipping" in r.message for r in caplog.records)


  def test_load_templates_skips_non_mapping_top_level(tmp_path, caplog):
      from scripts.pipeline.registry import load_templates

      _write_template(tmp_path, "listy", "- just\n- a\n- list\n")

      with caplog.at_level("WARNING", logger="pipeline.registry"):
          templates = load_templates(tmp_path)

      assert templates == []
      assert any("not a mapping" in r.message for r in caplog.records)


  def test_load_templates_skips_name_mismatch(tmp_path, caplog):
      from scripts.pipeline.registry import load_templates

      _write_template(
          tmp_path,
          "diy-style",
          "name: WRONG-NAME\nkind: video\norchestrator: make_video.py\n",
      )

      with caplog.at_level("WARNING", logger="pipeline.registry"):
          templates = load_templates(tmp_path)

      assert templates == []
      assert any("!= folder" in r.message for r in caplog.records)


  def test_load_templates_skips_bad_kind(tmp_path, caplog):
      from scripts.pipeline.registry import load_templates

      _write_template(tmp_path, "weird", "kind: hologram\norchestrator: make_video.py\n")

      with caplog.at_level("WARNING", logger="pipeline.registry"):
          templates = load_templates(tmp_path)

      assert templates == []
      assert any("invalid/missing kind" in r.message for r in caplog.records)


  def test_load_templates_skips_bad_orchestrator(tmp_path, caplog):
      from scripts.pipeline.registry import load_templates

      _write_template(tmp_path, "weird2", "kind: video\norchestrator: make_magic.py\n")

      with caplog.at_level("WARNING", logger="pipeline.registry"):
          templates = load_templates(tmp_path)

      assert templates == []
      assert any("invalid/missing orchestrator" in r.message for r in caplog.records)


  def test_load_templates_skips_carousel_without_carousel_kind(tmp_path, caplog):
      from scripts.pipeline.registry import load_templates

      _write_template(
          tmp_path,
          "carousel-x",
          "kind: carousel\norchestrator: make_carousel.py\n",
      )

      with caplog.at_level("WARNING", logger="pipeline.registry"):
          templates = load_templates(tmp_path)

      assert templates == []
      assert any("carousel_kind" in r.message for r in caplog.records)


  def test_load_templates_one_bad_one_good_keeps_the_good(tmp_path):
      from scripts.pipeline.registry import load_templates

      _write_template(tmp_path, "broken", "kind: nope\norchestrator: nope.py\n")
      _write_template(
          tmp_path,
          "news-reel",
          "kind: video\norchestrator: make_video.py\nratios: [vertical]\n",
      )

      templates = load_templates(tmp_path)

      assert [t.name for t in templates] == ["news-reel"]
  ```

- [ ] **Step 2: Run the whole file — expect PASS (impl already handles every skip path).**
  ```bash
  .venv/bin/python -m pytest tests/test_registry.py -v
  ```
  Expected: all tests pass (the 3 from earlier tasks + the 7 new skip tests). If any skip test FAILS, fix the corresponding branch in `scripts/pipeline/registry.py` `_parse_template` so the message substring matches and the bad template is dropped — do not change the test assertions.

- [ ] **Step 3: Commit.**
  ```bash
  git add tests/test_registry.py && git commit -m "registry: test malformed/invalid template.yaml is skipped with a warning"
  ```

---

### Task A.8: registry.py — all 8 real templates load against the live directory

**Files**
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_registry.py` (extend)

This is the integration check tying Tasks A.2/A.3 (the 8 backfilled sidecars) to A.6 (the loader). It loads the real `renderer/templates/` directory and asserts every template parses with the exact `kind` / `orchestrator` / `carousel_kind` / `ratios` from the contracts §8 mapping (DECISIONS D7).

Steps:

- [ ] **Step 1: Add the live-directory test.** Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_registry.py`:
  ```python
  # Repo root = two levels up from this test file (tests/ -> repo root).
  _REPO_ROOT = Path(__file__).resolve().parents[1]
  _TEMPLATES_DIR = _REPO_ROOT / "renderer" / "templates"

  # Canonical mapping from contracts §8 / DECISIONS D7 (8 templates, NOT 9).
  _EXPECTED = {
      "carousel-cover": ("carousel", "make_carousel.py", "cover"),
      "carousel-static": ("carousel", "make_carousel.py", "static"),
      "carousel-slide": ("carousel", "make_carousel.py", "slide"),
      "carousel-screenshot": ("carousel", "make_carousel.py", "screenshot"),
      "diy-style": ("video", "make_video.py", None),
      "news-reel": ("video", "make_video.py", None),
      "simple-fade": ("video", "make_simple_video.py", None),
      "tweet-frame": ("video", "make_simple_video.py", None),
  }


  def test_all_eight_real_templates_load():
      from scripts.pipeline.registry import load_templates

      templates = load_templates(_TEMPLATES_DIR)
      by_name = {t.name: t for t in templates}

      # Exactly the 8 expected templates, no more, no fewer.
      assert set(by_name) == set(_EXPECTED), (
          f"loaded {sorted(by_name)} != expected {sorted(_EXPECTED)}"
      )

      for name, (kind, orchestrator, carousel_kind) in _EXPECTED.items():
          t = by_name[name]
          assert t.kind == kind, f"{name}: kind {t.kind!r} != {kind!r}"
          assert t.orchestrator == orchestrator, (
              f"{name}: orchestrator {t.orchestrator!r} != {orchestrator!r}"
          )
          assert t.carousel_kind == carousel_kind, (
              f"{name}: carousel_kind {t.carousel_kind!r} != {carousel_kind!r}"
          )

      # All video templates are vertical; carousels offer all three ratios.
      for name in ("diy-style", "news-reel", "simple-fade", "tweet-frame"):
          assert by_name[name].ratios == ["vertical"], f"{name} ratios"
      for name in ("carousel-cover", "carousel-static", "carousel-slide", "carousel-screenshot"):
          assert by_name[name].ratios == ["square", "portrait", "vertical"], f"{name} ratios"


  def test_real_templates_sorted_by_name():
      from scripts.pipeline.registry import load_templates

      templates = load_templates(_TEMPLATES_DIR)
      names = [t.name for t in templates]
      assert names == sorted(names)
  ```

- [ ] **Step 2: Run — expect PASS.**
  ```bash
  .venv/bin/python -m pytest tests/test_registry.py::test_all_eight_real_templates_load tests/test_registry.py::test_real_templates_sorted_by_name -v
  ```
  Expected: 2 passed. If `set(by_name) != _EXPECTED`, a sidecar from Task A.2/A.3 is missing or has a typo in `kind`/`orchestrator`/`carousel_kind`/`name` — fix the offending `renderer/templates/<name>/template.yaml`, not the test.

- [ ] **Step 3: Run the FULL registry test file as a final gate.**
  ```bash
  .venv/bin/python -m pytest tests/test_registry.py -v
  ```
  Expected: every test passes (package import + happy path + defaults + 7 skip tests + 2 real-directory tests).

- [ ] **Step 4: Commit.**
  ```bash
  git add tests/test_registry.py && git commit -m "registry: assert all 8 real templates load with correct kind/orchestrator/ratios"
  ```

---


## Group B — Shared State & Multi-Source Discovery

### Task B.1: Preconditions + verify the `scripts.pipeline` package import (no harness creation)

**Group A owns the entire test harness and the package root.** Per DECISIONS D2 and issues_B blocker #1 / major #5, this group does NOT create `tests/conftest.py`, `tests/__init__.py`, `pytest.ini`, `scripts/__init__.py`, or any repo-root `./conftest.py`, and does NOT edit `requirements.txt` or install pytest. Group B only adds `scripts/pipeline/state.py`, `scripts/pipeline/sources.py`, and their test files. This task just confirms the foundation exists before building on it.

- Precondition: Group A provides the test harness — `tests/__init__.py`, `tests/conftest.py` (puts the repo ROOT on `sys.path`), and `pytest.ini` (`asyncio_mode = auto`, `testpaths = tests`). All imports use the `scripts.` prefix (DECISIONS D1).
- Precondition: Group A provides `scripts/__init__.py` (empty package marker) so `scripts` is a real package.
- Precondition: Group A provides `scripts/pipeline/__init__.py` holding the `Report` alias (CONTRACTS §1):
  ```python
  from __future__ import annotations

  from typing import Callable, Optional

  # The one and only communication contract between engine and UI.
  # stage:   short machine token — one of:
  #          "discover" | "rank" | "enrich" | "produce" | "done" | "error"
  # message: human-readable detail line (also the forwarded subprocess stdout line)
  # pct:     0.0–1.0 fractional progress, or None for indeterminate/black-box stages
  Report = Callable[[str, str, Optional[float]], None]
  ```
- Precondition: pytest **9.0.3** + pytest-asyncio **1.4.0** are already installed in `.venv` (DECISIONS D3); Group A pins them in `requirements.txt`. Group B must NOT install or pin anything.

**Files**
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_pipeline_import.py`

- [ ] **Step 1: Confirm the Group A harness + package root exist before writing any Group B code.** Run from the repo root:
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && test -f tests/conftest.py && test -f tests/__init__.py && test -f pytest.ini && test -f scripts/__init__.py && test -f scripts/pipeline/__init__.py && .venv/bin/python -m pytest --version && echo "HARNESS OK"
  ```
  Expected: prints a pytest version like `pytest 9.0.3` followed by `HARNESS OK`. If any file is missing, STOP — Group A has not landed yet; this group is blocked on it.

- [ ] **Step 2: Write the import smoke test for the `Report` alias.** Create `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_pipeline_import.py`:
  ```python
  from __future__ import annotations


  def test_report_alias_importable():
      from scripts.pipeline import Report  # noqa: F401

      # `print` is assignable to Report: print(stage, message, pct) works positionally.
      r: Report = print
      assert callable(r)
  ```

- [ ] **Step 3: Run it — expect PASS** (Group A already created `scripts/pipeline/__init__.py` with the alias, so this passes immediately; it guards against regressions in the contract import).
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_pipeline_import.py::test_report_alias_importable -v
  ```
  Expected: `1 passed`.

- [ ] **Step 4: Commit.** Branch off main first if you are on `main`.
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && git rev-parse --abbrev-ref HEAD | grep -qx main && git checkout -b feat/autopilot-tui || true
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && git add tests/test_pipeline_import.py && git commit -m "test(pipeline): smoke-test Report alias import (Group B)"
  ```

---

### Task B.2: `state.py` — pure `stall_badge()` helper (TDD)

Build the smallest, fully pure piece first: the stall-badge arithmetic. No UI, no clock. This is the function the spec §7 calls out as unit-testable with synthetic timestamps.

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/state.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_state.py`

- [ ] **Step 1: Write the failing test for `stall_badge` boundaries.** Create `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_state.py`:
  ```python
  from __future__ import annotations

  import pytest

  from scripts.pipeline.state import (
      STALL_SECONDS,
      WORKING_SECONDS,
      stall_badge,
  )


  def test_thresholds_are_the_documented_constants():
      assert WORKING_SECONDS == 10.0
      assert STALL_SECONDS == 30.0


  def test_normal_below_working_threshold():
      kind, text = stall_badge(0.0)
      assert kind == "normal"
      assert text == ""


  def test_working_boundary_is_strict_greater_than():
      # idle == 10.0 is still "normal" (boundary is strict >).
      assert stall_badge(10.0) == ("normal", "")


  def test_just_over_working_threshold_is_amber():
      kind, text = stall_badge(10.5)
      assert kind == "working"
      assert text == "…working 10s"  # floored to int


  def test_working_in_the_middle_band():
      kind, text = stall_badge(15.9)
      assert kind == "working"
      assert text == "…working 15s"  # floored to int


  def test_stall_boundary_is_strict_greater_than():
      # idle == 30.0 is still "working", NOT "stalled".
      kind, text = stall_badge(30.0)
      assert kind == "working"
      assert text == "…working 30s"


  def test_just_over_stall_threshold_is_red():
      kind, text = stall_badge(30.5)
      assert kind == "stalled"
      assert text == "⚠ stalled? 30s"  # floored to int


  def test_deep_stall():
      kind, text = stall_badge(120.0)
      assert kind == "stalled"
      assert text == "⚠ stalled? 120s"


  @pytest.mark.parametrize(
      "idle,expected_kind",
      [
          (0.0, "normal"),
          (9.99, "normal"),
          (10.0, "normal"),
          (10.01, "working"),
          (29.99, "working"),
          (30.0, "working"),
          (30.01, "stalled"),
          (999.0, "stalled"),
      ],
  )
  def test_badge_kind_bands(idle, expected_kind):
      assert stall_badge(idle)[0] == expected_kind
  ```

- [ ] **Step 2: Run it — expect FAIL (import error).**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_state.py -v
  ```
  Expected: `ModuleNotFoundError: No module named 'scripts.pipeline.state'`.

- [ ] **Step 3: Create `scripts/pipeline/state.py` with the constants + `stall_badge` only.** Create `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/state.py` (verbatim from CONTRACTS §3):
  ```python
  from __future__ import annotations

  # Stall thresholds (seconds). Constants, tunable. (spec §5.3)
  STALL_SECONDS = 30.0
  WORKING_SECONDS = 10.0


  def stall_badge(idle_seconds: float) -> tuple[str, str]:
      """Map idle time (monotonic() - item.last_update) to a (badge_kind, text).

      badge_kind is one of: "stalled" | "working" | "normal"
      Used by the UI to choose row styling (red / amber / normal) and label.
      Pure function — no clock access, no UI; caller passes the elapsed seconds.
      """
      secs = int(idle_seconds)
      if idle_seconds > STALL_SECONDS:
          return ("stalled", f"⚠ stalled? {secs}s")   # "⚠ stalled? {n}s"  (red)
      if idle_seconds > WORKING_SECONDS:
          return ("working", f"…working {secs}s")      # "…working {n}s"    (amber)
      return ("normal", "")                                  # spinner + message  (normal)
  ```

- [ ] **Step 4: Run the test — expect PASS.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_state.py -v
  ```
  Expected: all tests pass (`... passed`).

- [ ] **Step 5: Commit.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && git add scripts/pipeline/state.py tests/test_state.py && git commit -m "feat(pipeline): pure stall_badge() helper with boundary tests"
  ```

---

### Task B.3: `state.py` — `ItemState` dataclass + `Candidate` TypedDict + `bucket_text_length()` (TDD)

Add the per-item state container and the candidate-shape helpers. `format`/`template` default to `None` so `ItemState(candidate=c)` is constructible at queue time (binding form, per CONTRACTS §2).

**Files**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/state.py`
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_state.py`

- [ ] **Step 1: Add failing tests for `ItemState`, `STAGES`, and `bucket_text_length`.** Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_state.py`:
  ```python
  from scripts.pipeline.state import (  # noqa: E402
      STAGES,
      ItemState,
      bucket_text_length,
  )


  def test_stages_tuple_exact_order():
      assert STAGES == (
          "queued",
          "rank",
          "enrich",
          "produce",
          "done",
          "error",
          "cancelled",
      )


  def test_itemstate_minimal_construction_defaults():
      c = {"id": "abc", "title": "Hello"}
      item = ItemState(candidate=c)
      assert item.candidate is c
      assert item.format is None
      assert item.template is None
      assert item.stage == "queued"
      assert item.message == ""
      assert item.pct is None
      assert item.last_update == 0.0
      assert item.output_dir is None
      assert item.warnings == []


  def test_itemstate_warnings_are_independent_lists():
      a = ItemState(candidate={})
      b = ItemState(candidate={})
      a.warnings.append("video couldn't download — used screenshot")
      assert a.warnings == ["video couldn't download — used screenshot"]
      assert b.warnings == []  # not shared via mutable default


  def test_itemstate_accepts_full_fields():
      item = ItemState(
          candidate={"id": "x"},
          format="carousel",
          template="carousel-cover",
          stage="produce",
          message="rendering…",
          pct=0.5,
          last_update=123.4,
          output_dir="/tmp/out",
          warnings=["w"],
      )
      assert item.format == "carousel"
      assert item.template == "carousel-cover"
      assert item.stage == "produce"
      assert item.pct == 0.5
      assert item.output_dir == "/tmp/out"


  @pytest.mark.parametrize(
      "text,expected",
      [
          ("", "short"),
          (None, "short"),
          ("a" * 279, "short"),
          ("a" * 280, "medium"),
          ("a" * 1199, "medium"),
          ("a" * 1200, "long"),
          ("a" * 5000, "long"),
      ],
  )
  def test_bucket_text_length(text, expected):
      assert bucket_text_length(text) == expected
  ```

- [ ] **Step 2: Run it — expect FAIL (ImportError on the new names).**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_state.py -v
  ```
  Expected: `ImportError: cannot import name 'STAGES'` (or `'ItemState'` / `'bucket_text_length'`).

- [ ] **Step 3: Add the dataclass, TypedDict, STAGES, and bucketer to `state.py`.** Edit `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/state.py`. Replace the top section — replace:
  ```python
  from __future__ import annotations

  # Stall thresholds (seconds). Constants, tunable. (spec §5.3)
  ```
  with the imports plus the new declarations, inserted ABOVE the existing `STALL_SECONDS` constant block (verbatim from CONTRACTS §2):
  ```python
  from __future__ import annotations

  from dataclasses import dataclass, field
  from typing import TypedDict


  # Stage tokens an item can be in. The first 6 are also valid `report()` stages;
  # "queued" and "cancelled" are UI/lifecycle-only and never emitted by report().
  STAGES = ("queued", "rank", "enrich", "produce", "done", "error", "cancelled")


  @dataclass
  class ItemState:
      candidate: dict                  # normalized candidate dict — see "Candidate dict" below
      format: str | None = None        # "carousel" | "video" (confirmed on Screen 3)
      template: str | None = None      # chosen template name after rank + confirm
      stage: str = "queued"            # one of STAGES
      message: str = ""                # latest report() message
      pct: float | None = None         # latest report() pct, if any (0.0–1.0)
      last_update: float = 0.0         # time.monotonic() of last report()  ← stall key
      output_dir: str | None = None    # set on success (str(Path) of produce() result)
      warnings: list[str] = field(default_factory=list)  # non-fatal notices (e.g. video DL fail)


  class Candidate(TypedDict, total=False):
      # --- identity / provenance ---
      id: str                  # stable id; reddit post id, rss row id, or sha1(url)[:12]
      source: str              # "reddit" | "rss" | "url"
      source_handle: str       # subreddit ("r/LocalLLaMA"), feed handle, or "url"
      url: str                 # canonical permalink / article url (dedup + fetch key)
      # --- content ---
      title: str               # headline / post title (always present, may be "")
      body: str                # selftext / article body / summary ("" if none)
      author: str              # author handle ("" if unknown)
      posted_at: str           # ISO-8601 timestamp string ("" if unknown)
      # --- ranking signals (consumed by ranking.py) ---
      score: int               # engagement score (reddit upvotes / rss .score / 0) — SORT KEY
      num_comments: int        # engagement secondary signal (0 if unknown)
      media_type: str          # "image" | "video" | "none"  — drives hard_filter media check
      media_url: str | None    # downloadable media url, or None
      has_screenshot: bool     # True if a tweet/article screenshot is available/derivable
      text_length: str         # "short" | "medium" | "long" (bucketed from len(body+title))
      tags: list[str]          # topical tags (may be [])
      # --- raw passthrough (source-specific; opaque to engine) ---
      raw: dict                # original source payload (reddit attrs / jsonl row / fetch dict)


  def bucket_text_length(text: str) -> str:
      n = len(text or "")
      if n < 280:
          return "short"
      if n < 1200:
          return "medium"
      return "long"


  # Stall thresholds (seconds). Constants, tunable. (spec §5.3)
  ```
  (The trailing comment line `# Stall thresholds (seconds). Constants, tunable. (spec §5.3)` is the existing line — keep it so the existing `STALL_SECONDS = 30.0` / `WORKING_SECONDS = 10.0` block and `stall_badge` follow unchanged.)

- [ ] **Step 4: Run the test — expect PASS.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_state.py -v
  ```
  Expected: all tests pass.

- [ ] **Step 5: Commit.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && git add scripts/pipeline/state.py tests/test_state.py && git commit -m "feat(pipeline): ItemState + Candidate TypedDict + bucket_text_length"
  ```

---

### Task B.4: `sources.py` — pure helpers `dedup_key` / `engagement_key` / `fallback_id` (TDD)

Start `sources.py` with the three pure helpers from CONTRACTS §5. These have no I/O and underpin merge/dedup/sort. The `engagement_key` test pins the `int(... or 0)` coercion so a string score from the scrape path (issue major #4) can never crash the sort.

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/sources.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_sources.py`

- [ ] **Step 1: Write the failing test.** Create `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_sources.py`:
  ```python
  from __future__ import annotations

  import hashlib

  from scripts.pipeline.sources import (
      dedup_key,
      engagement_key,
      fallback_id,
  )


  def test_dedup_key_prefers_url():
      assert dedup_key({"url": "u1", "id": "i1"}) == "u1"


  def test_dedup_key_falls_back_to_id():
      assert dedup_key({"id": "i1"}) == "i1"


  def test_dedup_key_empty_when_neither():
      assert dedup_key({}) == ""


  def test_engagement_key_uses_score_then_comments():
      assert engagement_key({"score": 50, "num_comments": 7}) == (50, 7)


  def test_engagement_key_coerces_none_to_zero():
      # The RSS jsonl rows carry score: null — must not blow up.
      assert engagement_key({"score": None, "num_comments": None}) == (0, 0)


  def test_engagement_key_missing_keys_default_zero():
      assert engagement_key({}) == (0, 0)


  def test_engagement_key_coerces_string_score_from_scrape_path():
      # The reddit SCRAPE path hands the normalizer a STRING score; if any
      # candidate ever reaches engagement_key un-normalized, int() must protect
      # the sort from a str-vs-int comparison crash (issue major #4).
      assert engagement_key({"score": "50", "num_comments": "7"}) == (50, 7)


  def test_fallback_id_is_sha1_first_12():
      url = "https://example.com/a"
      expected = hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
      assert fallback_id(url) == expected
      assert len(fallback_id(url)) == 12
  ```

- [ ] **Step 2: Run it — expect FAIL.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_sources.py -v
  ```
  Expected: `ModuleNotFoundError: No module named 'scripts.pipeline.sources'`.

- [ ] **Step 3: Create `scripts/pipeline/sources.py` with the module header + the three helpers.** Per DECISIONS D1, sources.py imports project code via the `scripts.` prefix with the repo root on `sys.path` — NO `sys.path.insert` shim (this guarantees a single `fetch_reddit` module object shared with `engine.py`, resolving issue blocker #2). Create `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/sources.py` (helpers verbatim from CONTRACTS §5; the `read_*`/`discover` functions are added in later tasks):
  ```python
  from __future__ import annotations

  import hashlib
  import logging
  from pathlib import Path

  from scripts.pipeline import Report  # the callback alias (DECISIONS D1: scripts. prefix)
  from scripts.pipeline.state import bucket_text_length

  log = logging.getLogger("pipeline.sources")

  REPO_ROOT = Path(__file__).resolve().parents[2]   # .../ai-news-shorts-channel
  RAW_DIR = REPO_ROOT / "data" / "raw"


  # --- pure helpers --------------------------------------------------------

  def dedup_key(c: dict) -> str:
      """Primary collapse key for the merged pool: url, else id, else ''."""
      return c.get("url") or c.get("id") or ""


  def engagement_key(c: dict) -> tuple[int, int]:
      """DESCENDING sort key. Primary: score; tiebreak: num_comments.

      Coerces None / missing / str to int 0-or-value (RSS jsonl rows carry
      score: null; the reddit scrape path carries score as a string). This is the
      safety net that keeps the sort from comparing str vs int.
      """
      return (int(c.get("score") or 0), int(c.get("num_comments") or 0))


  def fallback_id(url: str) -> str:
      """Stable id when a source lacks one."""
      return hashlib.sha1(url.encode("utf-8")).hexdigest()[:12]
  ```

- [ ] **Step 4: Run the test — expect PASS.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_sources.py -v
  ```
  Expected: all 8 tests pass.

- [ ] **Step 5: Commit.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && git add scripts/pipeline/sources.py tests/test_sources.py && git commit -m "feat(sources): dedup/engagement/fallback_id pure helpers"
  ```

---

### Task B.5: `sources.py` — `read_rss()` reads newest `data/raw/*.jsonl` read-only (TDD)

The RSS source reads the NEWEST existing `data/raw/<YYYY-MM-DD>.jsonl` (one JSON object per line) and normalizes each row into the candidate dict. It NEVER runs `ingest.py`. Returns `[]` if no jsonl files exist. Tested against a tmp jsonl file — no Playwright, no network.

**Files**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/sources.py`
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_sources.py`

- [ ] **Step 1: Add failing tests for `_normalize_rss_row`, `_newest_jsonl`, and `read_rss`.** The reader resolves its raw-dir from the module-level `RAW_DIR`, which tests monkeypatch to a tmp dir. Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_sources.py`:
  ```python
  import json  # noqa: E402

  from scripts.pipeline.sources import (  # noqa: E402
      _newest_jsonl,
      _normalize_rss_row,
      read_rss,
  )


  def _capturing_report():
      calls = []

      def report(stage, message, pct=None):
          calls.append((stage, message, pct))

      return report, calls


  def test_normalize_rss_row_maps_jsonl_keys():
      row = {
          "id": "abc123",
          "source": "x",
          "source_handle": "@AnthropicAI",
          "url": "https://x.com/AnthropicAI/status/1",
          "title": "Big AI news",
          "body": "Some body text here",
          "author": "Anthropic",
          "posted_at": "2026-06-05T19:27:21+00:00",
          "score": 42,
          "raw_payload": None,
          "tags": ["ai"],
      }
      c = _normalize_rss_row(row)
      assert c["id"] == "abc123"
      assert c["source"] == "rss"
      assert c["source_handle"] == "@AnthropicAI"
      assert c["url"] == "https://x.com/AnthropicAI/status/1"
      assert c["title"] == "Big AI news"
      assert c["body"] == "Some body text here"
      assert c["author"] == "Anthropic"
      assert c["posted_at"] == "2026-06-05T19:27:21+00:00"
      assert c["score"] == 42
      assert c["num_comments"] == 0
      assert c["media_type"] == "none"
      assert c["media_url"] is None
      assert c["has_screenshot"] is False
      assert c["tags"] == ["ai"]
      assert c["raw"] == row
      # text_length bucketed from title + body
      assert c["text_length"] in ("short", "medium", "long")


  def test_normalize_rss_row_score_null_becomes_zero():
      # The real data/raw jsonl rows carry "score": null.
      row = {"id": "x", "url": "u", "title": "t", "body": "", "score": None}
      c = _normalize_rss_row(row)
      assert c["score"] == 0


  def test_normalize_rss_row_missing_keys_have_defaults():
      c = _normalize_rss_row({"id": "x", "url": "u"})
      assert c["title"] == ""
      assert c["body"] == ""
      assert c["author"] == ""
      assert c["posted_at"] == ""
      assert c["score"] == 0
      assert c["tags"] == []


  def test_newest_jsonl_picks_lexicographically_last(tmp_path):
      (tmp_path / "2026-06-01.jsonl").write_text("{}\n")
      (tmp_path / "2026-06-06.jsonl").write_text("{}\n")
      (tmp_path / "2026-06-03.jsonl").write_text("{}\n")
      newest = _newest_jsonl(tmp_path)
      assert newest is not None
      assert newest.name == "2026-06-06.jsonl"


  def test_newest_jsonl_none_when_empty(tmp_path):
      assert _newest_jsonl(tmp_path) is None


  def test_newest_jsonl_none_when_dir_missing(tmp_path):
      assert _newest_jsonl(tmp_path / "does-not-exist") is None


  def test_read_rss_reads_newest_file(tmp_path, monkeypatch):
      import scripts.pipeline.sources as sources_mod

      old = {"id": "old1", "url": "uold", "title": "old", "body": "", "score": 1}
      new1 = {"id": "n1", "url": "un1", "title": "new one", "body": "", "score": 9}
      new2 = {"id": "n2", "url": "un2", "title": "new two", "body": "", "score": 5}
      (tmp_path / "2026-06-01.jsonl").write_text(json.dumps(old) + "\n")
      (tmp_path / "2026-06-06.jsonl").write_text(
          json.dumps(new1) + "\n" + json.dumps(new2) + "\n"
      )
      monkeypatch.setattr(sources_mod, "RAW_DIR", tmp_path)

      report, calls = _capturing_report()
      out = read_rss(report)

      ids = {c["id"] for c in out}
      assert ids == {"n1", "n2"}              # only the newest file, not old1
      assert all(c["source"] == "rss" for c in out)
      assert any(s == "discover" for s, _, _ in calls)


  def test_read_rss_skips_blank_and_malformed_lines(tmp_path, monkeypatch):
      import scripts.pipeline.sources as sources_mod

      good = {"id": "g", "url": "ug", "title": "ok", "body": "", "score": 0}
      content = "\n".join([json.dumps(good), "", "{ not json", "   "]) + "\n"
      (tmp_path / "2026-06-06.jsonl").write_text(content)
      monkeypatch.setattr(sources_mod, "RAW_DIR", tmp_path)

      report, _ = _capturing_report()
      out = read_rss(report)
      assert [c["id"] for c in out] == ["g"]   # malformed/blank lines skipped


  def test_read_rss_empty_when_no_files(tmp_path, monkeypatch):
      import scripts.pipeline.sources as sources_mod

      monkeypatch.setattr(sources_mod, "RAW_DIR", tmp_path)
      report, _ = _capturing_report()
      assert read_rss(report) == []
  ```

- [ ] **Step 2: Run it — expect FAIL.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_sources.py -v
  ```
  Expected: `ImportError: cannot import name '_newest_jsonl'` (or `'_normalize_rss_row'` / `'read_rss'`).

- [ ] **Step 3: Implement `_normalize_rss_row`, `_newest_jsonl`, and `read_rss` in `sources.py`.** First move the `json` import to the top with the other stdlib imports — edit the import block of `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/sources.py`, replacing:
  ```python
  import hashlib
  import logging
  from pathlib import Path
  ```
  with:
  ```python
  import hashlib
  import json
  import logging
  from pathlib import Path
  ```
  Then append the RSS reader to the end of the file:
  ```python
  # --- RSS source (read newest data/raw/<date>.jsonl, read-only) ----------

  def _normalize_rss_row(row: dict) -> dict:
      """Normalize one data/raw/*.jsonl row into the candidate dict (CONTRACTS §2)."""
      title = row.get("title") or ""
      body = row.get("body") or ""
      return {
          "id": row.get("id") or "",
          "source": "rss",
          "source_handle": row.get("source_handle") or "",
          "url": row.get("url") or "",
          "title": title,
          "body": body,
          "author": row.get("author") or "",
          "posted_at": row.get("posted_at") or "",
          "score": int(row.get("score") or 0),
          "num_comments": 0,
          "media_type": "none",
          "media_url": None,
          "has_screenshot": False,
          "text_length": bucket_text_length(title + body),
          "tags": list(row.get("tags") or []),
          "raw": row,
      }


  def _newest_jsonl(raw_dir: Path) -> Path | None:
      """Return the lexicographically-last <date>.jsonl in raw_dir, or None.

      Filenames are YYYY-MM-DD.jsonl so lexical sort == chronological sort.
      """
      if not raw_dir.is_dir():
          return None
      files = sorted(raw_dir.glob("*.jsonl"))
      return files[-1] if files else None


  def read_rss(report: Report) -> list[dict]:
      """Read the NEWEST existing data/raw/<YYYY-MM-DD>.jsonl (one JSON object per
      line) and normalize each row to a candidate. Does NOT run ingest.py. Returns
      [] if no jsonl files exist."""
      newest = _newest_jsonl(RAW_DIR)
      if newest is None:
          report("discover", "no RSS data/raw/*.jsonl found", None)
          return []
      report("discover", f"reading {newest.name}…", None)
      out: list[dict] = []
      for line in newest.read_text(encoding="utf-8").splitlines():
          line = line.strip()
          if not line:
              continue
          try:
              row = json.loads(line)
          except json.JSONDecodeError:
              log.warning("skipping malformed jsonl line in %s", newest.name)
              continue
          if isinstance(row, dict):
              out.append(_normalize_rss_row(row))
      report("discover", f"read {len(out)} from {newest.name}", None)
      return out
  ```

- [ ] **Step 4: Run the test — expect PASS.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_sources.py -v
  ```
  Expected: all tests pass.

- [ ] **Step 5: Sanity-check against the real sample file (read-only, no assertions changed).** Confirm the reader normalizes the committed sample (`data/raw/2026-06-06.jsonl`, whose rows carry `"score": null`) without error:
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -c "from scripts.pipeline.sources import read_rss; rows = read_rss(print); print('candidates:', len(rows)); print('first source:', rows[0]['source'], '| score:', rows[0]['score'])"
  ```
  Expected: prints discover heartbeats then `candidates: <N>` (N > 0) and `first source: rss | score: 0` (sample rows carry `score: null` → coerced to 0).

- [ ] **Step 6: Commit.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && git add scripts/pipeline/sources.py tests/test_sources.py && git commit -m "feat(sources): read_rss reads newest data/raw jsonl read-only"
  ```

---

### Task B.6: `sources.py` — reddit + url normalizers and `read_url` (TDD)

Add the two normalizers (pure, fully tested) plus `read_url`, which wraps a single Playwright fetch. The normalizers are split out so they can be unit-tested without a browser; `read_url` is thin and stubbed in tests.

**Two distinct shapes, two normalizers (issue major #3):**
- `_normalize_reddit_post(attrs)` is the **SCRAPE path** — it reads reddit-flavored keys hand-built by `read_reddit` from the shreddit-post regex: `post-title`, `subreddit`, `score` (as a **string**), `num_comments` (string), `is_video`, `media_url`, `gallery_urls`, `permalink`. Its `int(... or 0)` coercion handles the string scores.
- `_normalize_url_fetch(fetch, url)` is the **FETCH-dict path** — it reads `fetch_reddit.fetch_post_playwright(url)`'s real return shape (verified at `scripts/fetch_reddit.py:130-145`): `title`, `selftext`, `subreddit` (already `'r/'`-stripped), `score`/`num_comments` (already **ints**), `is_video`, `is_gallery`, `media_url` (`""` for text posts), `gallery_urls`, `permalink`, `_screenshot_bytes` (raw bytes, NOT JSON-serializable). It pops `_screenshot_bytes` before storing `raw`.

The two never share a key set; do not feed a fetch dict to `_normalize_reddit_post` or vice versa.

**Files**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/sources.py`
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_sources.py`

- [ ] **Step 1: Add failing tests for `_normalize_reddit_post`, `_normalize_url_fetch`, and a stubbed `read_url`.** Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_sources.py`:
  ```python
  from scripts.pipeline.sources import (  # noqa: E402
      _normalize_reddit_post,
      _normalize_url_fetch,
      read_url,
  )


  def test_normalize_reddit_video_post():
      # SCRAPE-path shape: post-title/subreddit + STRING score (as read_reddit builds it).
      attrs = {
          "post-title": "Cool demo",
          "subreddit": "LocalLLaMA",
          "author": "someone",
          "score": "321",
          "num_comments": "44",
          "is_video": True,
          "media_url": None,
          "gallery_urls": [],
          "permalink": "/r/LocalLLaMA/comments/abc/cool/",
      }
      c = _normalize_reddit_post(attrs)
      assert c["source"] == "reddit"
      assert c["source_handle"] == "r/LocalLLaMA"
      assert c["title"] == "Cool demo"
      assert c["score"] == 321              # string coerced to int
      assert c["num_comments"] == 44
      assert c["media_type"] == "video"
      assert c["url"] == "https://www.reddit.com/r/LocalLLaMA/comments/abc/cool/"
      assert c["raw"] == attrs


  def test_normalize_reddit_image_post():
      attrs = {
          "post-title": "A picture",
          "subreddit": "art",
          "score": "10",
          "media_url": "https://i.redd.it/x.jpg",
          "permalink": "/r/art/comments/p/",
      }
      c = _normalize_reddit_post(attrs)
      assert c["media_type"] == "image"
      assert c["media_url"] == "https://i.redd.it/x.jpg"


  def test_normalize_reddit_gallery_is_image():
      attrs = {
          "post-title": "gallery",
          "subreddit": "pics",
          "gallery_urls": ["https://i.redd.it/a.jpg", "https://i.redd.it/b.jpg"],
          "permalink": "/r/pics/comments/g/",
      }
      c = _normalize_reddit_post(attrs)
      assert c["media_type"] == "image"


  def test_normalize_reddit_text_post_is_none():
      attrs = {
          "post-title": "just text",
          "subreddit": "AskReddit",
          "permalink": "/r/AskReddit/comments/t/",
      }
      c = _normalize_reddit_post(attrs)
      assert c["media_type"] == "none"
      assert c["media_url"] is None
      assert c["has_screenshot"] is False


  def test_normalize_url_fetch_pops_screenshot_bytes_and_sets_id():
      # FETCH-dict shape: title/selftext + INT score (as fetch_post_playwright returns).
      fetch = {
          "title": "Tweet headline",
          "selftext": "the body",
          "author": "user",
          "subreddit": "",
          "score": 0,
          "num_comments": 0,
          "is_video": False,
          "is_gallery": False,
          "media_url": "",
          "gallery_urls": [],
          "permalink": "/r/x/comments/y/",
          "_screenshot_bytes": b"PNGDATA",
      }
      url = "https://x.com/foo/status/1"
      c = _normalize_url_fetch(fetch, url)
      from scripts.pipeline.sources import fallback_id

      assert c["id"] == fallback_id(url)
      assert c["source"] == "url"
      assert c["source_handle"] == "url"
      assert c["url"] == url
      assert c["title"] == "Tweet headline"
      assert c["body"] == "the body"
      assert c["has_screenshot"] is True
      # screenshot bytes must be popped from the raw passthrough (not JSON-serializable)
      assert "_screenshot_bytes" not in c["raw"]


  def test_normalize_url_fetch_text_post_media_url_empty_string_to_none():
      # fetch dict media_url is "" for text posts -> normalize to None.
      fetch = {
          "title": "t",
          "selftext": "",
          "is_video": False,
          "is_gallery": False,
          "media_url": "",
          "gallery_urls": [],
          "score": 3,
          "num_comments": 1,
      }
      c = _normalize_url_fetch(fetch, "https://example.com/p")
      assert c["media_type"] == "none"
      assert c["media_url"] is None
      assert c["score"] == 3


  def test_read_url_returns_single_candidate(monkeypatch):
      import scripts.pipeline.sources as sources_mod

      fake_fetch = {
          "title": "T",
          "selftext": "B",
          "author": "a",
          "subreddit": "",
          "score": 7,
          "num_comments": 2,
          "is_video": False,
          "is_gallery": False,
          "media_url": "",
          "gallery_urls": [],
          "permalink": "",
          "_screenshot_bytes": None,
      }
      monkeypatch.setattr(
          sources_mod, "fetch_post_playwright", lambda u: dict(fake_fetch)
      )
      report, calls = _capturing_report()
      out = read_url("https://example.com/post", report)
      assert len(out) == 1
      assert out[0]["source"] == "url"
      assert out[0]["score"] == 7


  def test_read_url_empty_on_failed_fetch(monkeypatch):
      import scripts.pipeline.sources as sources_mod

      monkeypatch.setattr(sources_mod, "fetch_post_playwright", lambda u: {})
      report, _ = _capturing_report()
      assert read_url("https://example.com/post", report) == []
  ```

- [ ] **Step 2: Run it — expect FAIL.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_sources.py -v
  ```
  Expected: `ImportError: cannot import name '_normalize_reddit_post'` (or the other new names).

- [ ] **Step 3: Add the `fetch_reddit` library import, then implement the normalizers + `read_url`.** First extend the import block of `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/sources.py`. Per DECISIONS D1, import `fetch_reddit` via the `scripts.` prefix (the SAME path `engine.py` uses, so both share one module object and Group D's `monkeypatch.setattr(engine, "fetch_post_playwright", ...)` patches the same function — resolves issue blocker #2). Replace:
  ```python
  from scripts.pipeline import Report  # the callback alias (DECISIONS D1: scripts. prefix)
  from scripts.pipeline.state import bucket_text_length
  ```
  with:
  ```python
  from scripts.pipeline import Report  # the callback alias (DECISIONS D1: scripts. prefix)
  from scripts.pipeline.state import bucket_text_length

  # fetch_reddit.py lives in scripts/ (the parent package). Imported as a library
  # via the scripts. prefix per DECISIONS D1 — the repo root is on sys.path and
  # scripts/__init__.py makes `scripts` a real package. NO sys.path.insert shim,
  # so engine.py importing the same name gets the SAME module object.
  from scripts.fetch_reddit import fetch_post_playwright
  ```
  Then append the normalizers and `read_url` at the end of the file:
  ```python
  # --- reddit + url normalizers --------------------------------------------

  def _reddit_media_type(attrs: dict) -> str:
      """Map reddit shreddit / fetch attrs to media_type ("video"|"image"|"none")."""
      if attrs.get("is_video"):
          return "video"
      if attrs.get("media_url") or attrs.get("gallery_urls"):
          return "image"
      return "none"


  def _normalize_reddit_post(attrs: dict) -> dict:
      """Normalize SCRAPE-path reddit attrs into a candidate (issue major #3).

      `attrs` is the dict read_reddit hand-builds from the shreddit-post regex:
      post-title, subreddit, author, score (STRING), num_comments (STRING),
      is_video, media_url, gallery_urls, permalink. Do NOT pass a
      fetch_post_playwright dict here — that goes through _normalize_url_fetch.
      """
      title = attrs.get("post-title") or ""
      body = attrs.get("selftext") or ""
      subreddit = attrs.get("subreddit") or ""
      permalink = attrs.get("permalink") or ""
      media_type = _reddit_media_type(attrs)
      has_screenshot = bool(attrs.get("_screenshot_bytes"))
      return {
          "id": attrs.get("id") or fallback_id(permalink or title),
          "source": "reddit",
          "source_handle": f"r/{subreddit}" if subreddit else "reddit",
          "url": f"https://www.reddit.com{permalink}" if permalink else "",
          "title": title,
          "body": body,
          "author": attrs.get("author") or "",
          "posted_at": attrs.get("posted_at") or "",
          "score": int(attrs.get("score") or 0),         # string -> int
          "num_comments": int(attrs.get("num_comments") or 0),
          "media_type": media_type,
          "media_url": attrs.get("media_url") or None,
          "has_screenshot": has_screenshot,
          "text_length": bucket_text_length(title + body),
          "tags": list(attrs.get("tags") or []),
          "raw": attrs,
      }


  def _normalize_url_fetch(fetch: dict, url: str) -> dict:
      """Normalize FETCH-dict path: a single fetch_post_playwright(url) dict into a
      candidate (issue major #3). Reads `title`/`selftext` and ALREADY-INT
      score/num_comments. Pops `_screenshot_bytes` (raw bytes, not JSON
      serializable) before storing the raw passthrough; records its presence in
      `has_screenshot`.
      """
      raw = dict(fetch)
      screenshot_bytes = raw.pop("_screenshot_bytes", None)
      title = raw.get("title") or ""
      body = raw.get("selftext") or ""
      media_type = _reddit_media_type(raw)
      return {
          "id": fallback_id(url),
          "source": "url",
          "source_handle": "url",
          "url": url,
          "title": title,
          "body": body,
          "author": raw.get("author") or "",
          "posted_at": raw.get("posted_at") or "",
          "score": int(raw.get("score") or 0),
          "num_comments": int(raw.get("num_comments") or 0),
          "media_type": media_type,
          "media_url": raw.get("media_url") or None,   # "" -> None for text posts
          "has_screenshot": bool(screenshot_bytes),
          "text_length": bucket_text_length(title + body),
          "tags": [],
          "raw": raw,
      }


  def read_url(url: str, report: Report) -> list[dict]:
      """Single fetch_reddit.fetch_post_playwright(url) -> [candidate] (length 0 or 1).
      Pops `_screenshot_bytes` from the fetch dict before normalizing."""
      report("discover", f"fetching {url}…", None)
      fetch = fetch_post_playwright(url)
      if not fetch:
          report("discover", f"no post found at {url}", None)
          return []
      return [_normalize_url_fetch(fetch, url)]
  ```

- [ ] **Step 4: Run the test — expect PASS.** (No browser is launched — `_normalize_*` are pure and `read_url` calls a stubbed `fetch_post_playwright`.)
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_sources.py -v
  ```
  Expected: all tests pass.

- [ ] **Step 5: Commit.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && git add scripts/pipeline/sources.py tests/test_sources.py && git commit -m "feat(sources): reddit/url normalizers + read_url"
  ```

---

### Task B.7: `sources.py` — `read_reddit()` with a ~2s black-box heartbeat thread (TDD)

The reddit reader Playwright-scrapes each subreddit. Per spec §5.3 and DECISIONS D10 (assigned to Group B), the blocking `page.goto`/`wait_for_timeout` must NOT let the stall timer climb past 10s/30s for a healthy scrape: a background heartbeat must emit a bare `report("discover", "…", None)` roughly every 2s while the scrape blocks. We implement the minimal correct form: a `_heartbeat(report, stop_event, label)` loop run on a daemon thread, started before the blocking work and stopped after. The heartbeat loop itself is pure-ish (no browser) and unit-tested with a fake clock-free `threading.Event`; the Playwright scrape body is not exercised in tests.

**Files**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/sources.py`
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_sources.py`

- [ ] **Step 1: Add a failing test for the heartbeat loop.** Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_sources.py`:
  ```python
  import threading  # noqa: E402

  from scripts.pipeline.sources import (  # noqa: E402
      HEARTBEAT_INTERVAL_SECONDS,
      _heartbeat,
  )


  def test_heartbeat_interval_is_about_two_seconds():
      assert HEARTBEAT_INTERVAL_SECONDS == 2.0


  def test_heartbeat_emits_until_stopped(monkeypatch):
      # Drive the loop without real sleeping: each Event.wait() call records the
      # requested timeout and returns False twice (loop continues) then True (stop).
      waits = []
      returns = iter([False, False, True])

      class FakeEvent:
          def wait(self, timeout=None):
              waits.append(timeout)
              return next(returns)

      report, calls = _capturing_report()
      _heartbeat(report, FakeEvent(), "scanning r/LocalLLaMA…")

      # Two heartbeats emitted (the two False returns); the True return stops it.
      assert len(calls) == 2
      assert all(stage == "discover" for stage, _, _ in calls)
      assert all(pct is None for _, _, pct in calls)
      assert all(msg == "scanning r/LocalLLaMA…" for _, msg, _ in calls)
      # Each wait used the ~2s interval.
      assert waits == [2.0, 2.0, 2.0]


  def test_heartbeat_stops_immediately_when_already_set():
      ev = threading.Event()
      ev.set()
      report, calls = _capturing_report()
      _heartbeat(report, ev, "x")
      assert calls == []   # first wait() returns True -> no heartbeat emitted
  ```

- [ ] **Step 2: Run it — expect FAIL.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_sources.py -v
  ```
  Expected: `ImportError: cannot import name 'HEARTBEAT_INTERVAL_SECONDS'` (or `'_heartbeat'`).

- [ ] **Step 3: Implement the heartbeat + `read_reddit` in `sources.py`.** First add `threading` and `time` to the top import block of `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/sources.py` — replace:
  ```python
  import hashlib
  import json
  import logging
  from pathlib import Path
  ```
  with:
  ```python
  import hashlib
  import json
  import logging
  import threading
  import time
  from pathlib import Path
  ```
  Then add the heartbeat constant near `RAW_DIR` (after the `RAW_DIR = ...` line):
  ```python
  RAW_DIR = REPO_ROOT / "data" / "raw"

  # Black-box heartbeat cadence (spec §5.3, DECISIONS D10): while a blocking
  # Playwright scrape runs, emit a bare report() ~every 2s so the stall timer
  # stays fresh and a healthy scrape never shows "⚠ stalled?".
  HEARTBEAT_INTERVAL_SECONDS = 2.0
  ```
  Then append the heartbeat helper and `read_reddit` at the end of the file:
  ```python
  # --- reddit source (Playwright scrape with black-box heartbeat) ----------

  def _heartbeat(report: Report, stop_event: threading.Event, label: str) -> None:
      """Emit a bare report("discover", label, None) ~every 2s until stop_event is
      set. Runs on a daemon thread alongside the blocking Playwright work so the
      stall timer stays fresh (spec §5.3). Uses Event.wait(timeout) as the sleep
      so stopping is immediate and testable with a fake event."""
      while not stop_event.wait(HEARTBEAT_INTERVAL_SECONDS):
          report("discover", label, None)


  def _scrape_subreddit(name: str, report: Report) -> list[dict]:
      """Load one subreddit's /hot/ page (blocking) under a 2s heartbeat, parse
      shreddit-post tags, and return candidates. Returns [] on network/timeout."""
      import re

      from playwright.sync_api import sync_playwright

      handle = f"r/{name}"
      label = f"scanning {handle}…"
      report("discover", label, None)

      stop = threading.Event()
      hb = threading.Thread(
          target=_heartbeat, args=(report, stop, label), daemon=True
      )
      hb.start()
      html = ""
      try:
          with sync_playwright() as p:
              browser = p.chromium.launch(headless=True)
              ctx = browser.new_context()
              page = ctx.new_page()
              try:
                  page.goto(
                      f"https://www.reddit.com/r/{name}/hot/",
                      wait_until="domcontentloaded",
                      timeout=20000,
                  )
                  page.wait_for_timeout(3000)
                  html = page.content()
              except Exception as e:  # network/timeout — skip this sub, keep going
                  log.warning("failed to load %s: %s", handle, e)
                  html = ""
              browser.close()
      finally:
          stop.set()           # stop the heartbeat no matter what
          hb.join(timeout=5)

      out: list[dict] = []
      for tag in re.findall(r"<shreddit-post[^>]+>", html):
          attrs = dict(re.findall(r'([\w-]+)="([^"]*?)"', tag))
          title = attrs.get("post-title", "")
          if not title:
              continue
          out.append(
              _normalize_reddit_post(
                  {
                      "post-title": title,
                      "subreddit": attrs.get("subreddit", name),
                      "author": attrs.get("author", ""),
                      "score": attrs.get("score", "0"),          # STRING (scrape path)
                      "num_comments": attrs.get("comment-count", "0"),
                      "is_video": "is-video-post" in tag
                      or attrs.get("post-type") == "video",
                      "media_url": None,
                      "gallery_urls": [],
                      "permalink": attrs.get("permalink", ""),
                  }
              )
          )
      report("discover", f"{handle}: {len(out)} so far", None)
      return out


  def read_reddit(subreddits: list[str], report: Report) -> list[dict]:
      """Playwright scrape of each subreddit -> list[candidate]. Black-box stage:
      one report() per sub plus a ~2s heartbeat during the blocking page load
      (spec §5.3); pct stays None. (mirrors current autopilot.discover_posts
      shreddit-post extraction)."""
      out: list[dict] = []
      for sub in subreddits:
          name = sub[2:] if sub.startswith("r/") else sub
          out.extend(_scrape_subreddit(name, report))
          time.sleep(1)
      return out
  ```

- [ ] **Step 4: Run the test — expect PASS.** (Only `_heartbeat` is exercised; the Playwright-backed `_scrape_subreddit`/`read_reddit` are not.)
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_sources.py -v
  ```
  Expected: all tests pass.

- [ ] **Step 5: Commit.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && git add scripts/pipeline/sources.py tests/test_sources.py && git commit -m "feat(sources): read_reddit scrape with ~2s black-box heartbeat (spec 5.3)"
  ```

---

### Task B.8: `sources.py` — `discover()` merges, dedups, and engagement-sorts the pool (TDD)

The top-level entry that fans out to the three readers, merges them, dedups by `url` (fallback `id`) keeping the higher-`engagement_key` on collision, sorts DESCENDING by engagement, and returns the pool. Empty-string keys are never merged together. Tested by stubbing the three readers so no browser/network runs.

**Files**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/sources.py`
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_sources.py`

- [ ] **Step 1: Add failing tests for `_merge_dedup_sort` (pure) and `discover` (readers stubbed).** Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_sources.py`:
  ```python
  from scripts.pipeline.sources import (  # noqa: E402
      _merge_dedup_sort,
      discover,
  )


  def test_merge_dedup_sort_sorts_descending_by_score():
      pool = _merge_dedup_sort(
          [
              {"url": "a", "score": 5, "num_comments": 0},
              {"url": "b", "score": 50, "num_comments": 0},
              {"url": "c", "score": 20, "num_comments": 0},
          ]
      )
      assert [c["url"] for c in pool] == ["b", "c", "a"]


  def test_merge_dedup_sort_tiebreaks_on_num_comments():
      pool = _merge_dedup_sort(
          [
              {"url": "a", "score": 10, "num_comments": 2},
              {"url": "b", "score": 10, "num_comments": 99},
          ]
      )
      assert [c["url"] for c in pool] == ["b", "a"]


  def test_merge_dedup_collapses_on_url_keeping_higher_engagement():
      pool = _merge_dedup_sort(
          [
              {"url": "dup", "score": 5, "num_comments": 1},
              {"url": "dup", "score": 80, "num_comments": 0},  # higher score wins
              {"url": "other", "score": 1, "num_comments": 0},
          ]
      )
      urls = [c["url"] for c in pool]
      assert urls.count("dup") == 1
      dup = next(c for c in pool if c["url"] == "dup")
      assert dup["score"] == 80


  def test_merge_dedup_uses_id_when_no_url():
      pool = _merge_dedup_sort(
          [
              {"id": "i1", "score": 3, "num_comments": 0},
              {"id": "i1", "score": 9, "num_comments": 0},
          ]
      )
      assert len(pool) == 1
      assert pool[0]["score"] == 9


  def test_merge_dedup_empty_keys_are_never_merged():
      # Two candidates with neither url nor id must both survive.
      pool = _merge_dedup_sort(
          [
              {"title": "x", "score": 1, "num_comments": 0},
              {"title": "y", "score": 2, "num_comments": 0},
          ]
      )
      assert len(pool) == 2


  def test_discover_fans_out_merges_dedups_sorts(monkeypatch):
      import scripts.pipeline.sources as sources_mod

      monkeypatch.setattr(
          sources_mod,
          "read_reddit",
          lambda subs, report: [
              {"url": "r1", "score": 100, "num_comments": 0, "source": "reddit"},
              {"url": "shared", "score": 10, "num_comments": 0, "source": "reddit"},
          ],
      )
      monkeypatch.setattr(
          sources_mod,
          "read_rss",
          lambda report: [
              {"url": "rss1", "score": 50, "num_comments": 0, "source": "rss"},
              {"url": "shared", "score": 70, "num_comments": 0, "source": "rss"},
          ],
      )
      monkeypatch.setattr(
          sources_mod,
          "read_url",
          lambda url, report: [
              {"url": "u1", "score": 5, "num_comments": 0, "source": "url"}
          ],
      )

      report, calls = _capturing_report()
      pool = discover(
          {
              "reddit_subs": ["r/LocalLLaMA"],
              "rss_feeds": True,
              "pasted_url": "https://example.com/x",
          },
          report,
      )

      urls = [c["url"] for c in pool]
      # shared collapsed once, sorted by score desc: r1(100) shared(70) rss1(50) u1(5)
      assert urls == ["r1", "shared", "rss1", "u1"]
      shared = next(c for c in pool if c["url"] == "shared")
      assert shared["score"] == 70  # higher-engagement copy kept (rss)
      # final summary report
      assert calls[-1][0] == "discover"
      assert calls[-1][2] == 1.0
      assert "found 4 candidates" in calls[-1][1]


  def test_discover_respects_disabled_sources(monkeypatch):
      import scripts.pipeline.sources as sources_mod

      called = {"reddit": False, "rss": False, "url": False}

      def reddit(subs, report):
          called["reddit"] = True
          return []

      def rss(report):
          called["rss"] = True
          return []

      def url(u, report):
          called["url"] = True
          return []

      monkeypatch.setattr(sources_mod, "read_reddit", reddit)
      monkeypatch.setattr(sources_mod, "read_rss", rss)
      monkeypatch.setattr(sources_mod, "read_url", url)

      report, _ = _capturing_report()
      discover({"reddit_subs": [], "rss_feeds": False, "pasted_url": None}, report)
      assert called == {"reddit": False, "rss": False, "url": False}
  ```

- [ ] **Step 2: Run it — expect FAIL.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_sources.py -v
  ```
  Expected: `ImportError: cannot import name '_merge_dedup_sort'` (or `'discover'`).

- [ ] **Step 3: Implement `_merge_dedup_sort` and `discover` in `sources.py`.** Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/sources.py`:
  ```python
  # --- merge / dedup / sort + top-level discover ---------------------------

  def _merge_dedup_sort(candidates: list[dict]) -> list[dict]:
      """Collapse by dedup_key (keep higher engagement on collision), then sort
      DESCENDING by engagement_key. Empty-string keys are never merged together.
      """
      best: dict[str, dict] = {}
      no_key: list[dict] = []
      for c in candidates:
          k = dedup_key(c)
          if not k:
              no_key.append(c)
              continue
          existing = best.get(k)
          if existing is None or engagement_key(c) > engagement_key(existing):
              best[k] = c
      pool = list(best.values()) + no_key
      pool.sort(key=engagement_key, reverse=True)
      return pool


  def discover(sources: dict, report: Report) -> list[dict]:
      """Pull candidates from all enabled sources into one ranked pool.

      sources schema (from Screen 1):
          {
            "reddit_subs": list[str],   # e.g. ["r/LocalLLaMA"]; [] = skip
            "rss_feeds":   bool,        # True = read latest data/raw/*.jsonl
            "pasted_url":  str | None,  # single URL to fetch, or None
          }
      """
      pool: list[dict] = []
      reddit_subs = sources.get("reddit_subs") or []
      if reddit_subs:
          pool.extend(read_reddit(reddit_subs, report))
      if sources.get("rss_feeds"):
          pool.extend(read_rss(report))
      pasted_url = sources.get("pasted_url")
      if pasted_url:
          pool.extend(read_url(pasted_url, report))
      pool = _merge_dedup_sort(pool)
      report("discover", f"found {len(pool)} candidates", 1.0)
      return pool
  ```

- [ ] **Step 4: Run the full sources suite — expect PASS.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_sources.py -v
  ```
  Expected: all tests pass.

- [ ] **Step 5: Run the entire Group B suite together to confirm no cross-file breakage.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && .venv/bin/python -m pytest tests/test_pipeline_import.py tests/test_state.py tests/test_sources.py -v
  ```
  Expected: all tests pass.

- [ ] **Step 6: Commit.**
  ```bash
  cd /Users/iamankit/Desktop/Experiments/ai-news-shorts-channel && git add scripts/pipeline/sources.py tests/test_sources.py && git commit -m "feat(sources): discover() merges+dedups+sorts the candidate pool"
  ```

---


## Group C — Template Ranking


All tasks build `scripts/pipeline/ranking.py` and its test file `tests/test_ranking.py`.

**Preconditions (must already exist before starting Group C — do NOT create these here):**
- **Requires the Group A test harness.** Group A (and only Group A) owns `tests/__init__.py`, `tests/conftest.py` (puts the repo root on `sys.path`), `pytest.ini`, and `scripts/__init__.py`. Group C must NOT create or overwrite any of these. (D2)
- **Precondition: Group A provides `scripts/pipeline/__init__.py`** — defines `Report = Callable[[str, str, Optional[float]], None]`. (D1)
- **Precondition: Group A provides `scripts/pipeline/registry.py`** — defines `Template`, `TemplateFits`, `TemplateInputs` (frozen dataclasses) and the module constants `VALID_KINDS`, `VALID_MEDIA`, `VALID_TEXT_LENGTH`, `VALID_RATIOS`.
- Pinned deps are already installed in `.venv` (textual 8.2.7, pytest 9.0.3, pytest-asyncio 1.4.0 per D3) and `anthropic>=0.49.0` is installed (verified `anthropic 0.107.0`). **Group C must NOT touch `requirements.txt`** (Group A owns it, D3).

**Import scheme (D1):** the repo root is on `sys.path` and all project imports use the `scripts.` prefix. Tests import via `from scripts.pipeline.ranking import ...` and `from scripts.pipeline.registry import ...`. Inside `scripts/pipeline/ranking.py`, intra-package imports are relative (`from . import Report`, `from .registry import Template`) — this is consistent with D1 because the package itself is reached as `scripts.pipeline`, and it matches contracts.md §6 verbatim. There is NO `sys.path.insert(...)` shim in `ranking.py`.

Run all tests with the repo venv: `.venv/bin/python -m pytest tests/test_ranking.py -v`. All paths below are absolute-from-repo-root (`/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel`). The ranking module **never** imports `textual` and **never** reads back from `report`.

> **Ratio note (D10 §3.2):** `hard_filter` must see the SAME `fmt`/`ratio` that `produce()` will use; Group E confirms the ratio/format is fixed on Screen 3 BEFORE `rank_templates`/`hard_filter` run. Contracts §6 documents a ratio-mismatch rejection (`reason = f"ratio {ratio} unsupported"`), so `hard_filter` takes a keyword-only `ratio` argument (default `None` = "any"); the positional part of the signature `(candidate, templates, fmt)` matches contracts.md §6 exactly.

---

### Task C.1: `hard_filter()` — drop templates that cannot render this post

**Files**
- Create: `scripts/pipeline/ranking.py`
- Test: `tests/test_ranking.py`

`hard_filter` is code-only and free. It rejects a template if ANY of: (a) `template.kind != fmt`; (b) the template needs media but the post has neither media nor a screenshot; (c) the template declares ratios and the chosen ratio is not among them. Eligible templates preserve registry order. Rejections carry a short human reason for the greyed-out UI.

- [ ] **Step 1: Write the failing test for `hard_filter`.** Create `tests/test_ranking.py` with a small helper that builds real `Template` objects (so we test against the actual registry types), then assertions covering kind mismatch, needs-media-without-media, needs-media-satisfied-by-screenshot, and ratio mismatch.

```python
# tests/test_ranking.py
from __future__ import annotations

from pathlib import Path

import pytest

from scripts.pipeline.ranking import hard_filter
from scripts.pipeline.registry import Template, TemplateFits, TemplateInputs


def _tpl(
    name: str,
    kind: str,
    *,
    needs_media: bool = False,
    ratios: list[str] | None = None,
    media: list[str] | None = None,
    text_length: list[str] | None = None,
) -> Template:
    return Template(
        name=name,
        kind=kind,
        orchestrator="make_carousel.py" if kind == "carousel" else "make_video.py",
        ratios=list(ratios or []),
        fits=TemplateFits(
            media=list(media or ["image", "video", "none"]),
            text_length=list(text_length or ["short", "medium", "long"]),
            best_for="",
        ),
        inputs=TemplateInputs(needs_media=needs_media, needs_tts=False, multi_slide=False),
        path=Path("renderer/templates") / name,
        carousel_kind=("cover" if kind == "carousel" else None),
    )


def _candidate(**over) -> dict:
    base = {
        "id": "x1",
        "title": "Some post",
        "body": "body text",
        "media_type": "image",
        "media_url": "https://example.com/a.png",
        "has_screenshot": False,
        "text_length": "short",
        "score": 10,
        "num_comments": 2,
    }
    base.update(over)
    return base


def test_hard_filter_drops_wrong_kind():
    video = _tpl("diy-style", "video")
    carousel = _tpl("carousel-cover", "carousel")
    eligible, rejected = hard_filter(_candidate(), [video, carousel], "carousel")
    assert [t.name for t in eligible] == ["carousel-cover"]
    assert len(rejected) == 1
    rej_tpl, reason = rejected[0]
    assert rej_tpl.name == "diy-style"
    assert reason == "needs video, you chose carousel"


def test_hard_filter_drops_needs_media_when_post_has_none():
    needs = _tpl("carousel-slide", "carousel", needs_media=True)
    cand = _candidate(media_type="none", media_url=None, has_screenshot=False)
    eligible, rejected = hard_filter(cand, [needs], "carousel")
    assert eligible == []
    assert rejected[0][1] == "needs media; post has none"


def test_hard_filter_needs_media_satisfied_by_screenshot():
    needs = _tpl("carousel-screenshot", "carousel", needs_media=True)
    cand = _candidate(media_type="none", media_url=None, has_screenshot=True)
    eligible, rejected = hard_filter(cand, [needs], "carousel")
    assert [t.name for t in eligible] == ["carousel-screenshot"]
    assert rejected == []


def test_hard_filter_ratio_mismatch():
    vertical_only = _tpl("diy-style", "video", ratios=["vertical"])
    eligible, rejected = hard_filter(_candidate(), [vertical_only], "video", ratio="square")
    assert eligible == []
    assert rejected[0][1] == "ratio square unsupported"


def test_hard_filter_ratio_ok_and_no_ratio_declared():
    any_ratio = _tpl("carousel-cover", "carousel", ratios=[])
    declared = _tpl("carousel-slide", "carousel", ratios=["square", "vertical"])
    eligible, rejected = hard_filter(
        _candidate(), [any_ratio, declared], "carousel", ratio="square"
    )
    assert [t.name for t in eligible] == ["carousel-cover", "carousel-slide"]
    assert rejected == []
```

- [ ] **Step 2: Run the test — expect FAIL (module does not exist).**

```bash
.venv/bin/python -m pytest tests/test_ranking.py -v
```
Expected: a collection error / `ModuleNotFoundError: No module named 'scripts.pipeline.ranking'` (or `ImportError` for `hard_filter`).

- [ ] **Step 3: Implement `hard_filter` (minimal — just the filter).** Create `scripts/pipeline/ranking.py`. The module header matches contracts.md §6 verbatim. `hard_filter` takes a keyword-only `ratio` so it matches how `produce()` knows the chosen ratio (D10 §3.2); the contract shows the rejection reasons verbatim.

```python
# scripts/pipeline/ranking.py
from __future__ import annotations

import logging
import os
from typing import Any

from . import Report
from .registry import Template

log = logging.getLogger("pipeline.ranking")

RANK_MODEL = "claude-sonnet-4-5-20250514"   # same model id as auto_draft.py


def hard_filter(
    candidate: dict,
    templates: list[Template],
    fmt: str,                      # "carousel" | "video"  (the chosen format)
    ratio: str | None = None,      # chosen ratio token, or None for "any"
) -> tuple[list[Template], list[tuple[Template, str]]]:
    """Code-only, free filter. Returns (eligible, rejected).

    rejected is a list of (template, reason) where reason is a short human string
    shown greyed in the UI. A template is rejected if ANY hold:
      - template.kind != fmt
            reason = f"needs {template.kind}, you chose {fmt}"
      - template.inputs.needs_media and candidate media_type == "none"
            and not candidate.has_screenshot
            reason = "needs media; post has none"
      - template.ratios and chosen ratio not in template.ratios   (ratio mismatch)
            reason = f"ratio {ratio} unsupported"
    Eligible templates preserve registry order.
    """
    eligible: list[Template] = []
    rejected: list[tuple[Template, str]] = []

    for t in templates:
        if t.kind != fmt:
            rejected.append((t, f"needs {t.kind}, you chose {fmt}"))
            continue
        has_media = (candidate.get("media_type") != "none") or bool(
            candidate.get("has_screenshot")
        )
        if t.inputs.needs_media and not has_media:
            rejected.append((t, "needs media; post has none"))
            continue
        if t.ratios and ratio is not None and ratio not in t.ratios:
            rejected.append((t, f"ratio {ratio} unsupported"))
            continue
        eligible.append(t)

    return eligible, rejected
```

- [ ] **Step 4: Run the test — expect PASS.**

```bash
.venv/bin/python -m pytest tests/test_ranking.py -v
```
Expected: 5 passed.

- [ ] **Step 5: Commit.**

```bash
git add scripts/pipeline/ranking.py tests/test_ranking.py
git commit -m "ranking: hard_filter drops templates that cannot render a post"
```

---

### Task C.2: deterministic fallback scorer (`_fallback_scores`)

**Files**
- Modify: `scripts/pipeline/ranking.py`
- Test: `tests/test_ranking.py`

`_fallback_scores` is the offline, deterministic scorer used when there is no `ANTHROPIC_API_KEY` (or the API fails). Score per eligible template is `media_pt + text_pt + base_pt` where each hit is `2.0`, baseline is `1.0` → range `1.0–5.0`. Sorted DESCENDING by score; stable on registry order for ties.

- [ ] **Step 1: Write the failing test for `_fallback_scores`.** Append to `tests/test_ranking.py`. We reuse `_tpl` / `_candidate` from Task C.1 (same file). Import `_fallback_scores` at the top with the other imports.

First update the import line at the top of `tests/test_ranking.py`:

```python
from scripts.pipeline.ranking import _fallback_scores, hard_filter
```

Then append these tests to `tests/test_ranking.py`:

```python
def test_fallback_full_match_scores_5():
    t = _tpl(
        "carousel-cover",
        "carousel",
        media=["image", "video"],
        text_length=["short", "medium"],
    )
    cand = _candidate(media_type="image", text_length="short")
    out = _fallback_scores(cand, [t], "carousel")
    assert out == [
        {
            "template": "carousel-cover",
            "score": 5.0,
            "reason": "rule-of-thumb: media=hit, text=hit",
        }
    ]


def test_fallback_media_miss_text_hit_scores_3():
    t = _tpl(
        "carousel-cover",
        "carousel",
        media=["video"],
        text_length=["short"],
    )
    cand = _candidate(media_type="image", text_length="short")
    out = _fallback_scores(cand, [t], "carousel")
    assert out[0]["score"] == 3.0
    assert out[0]["reason"] == "rule-of-thumb: media=miss, text=hit"


def test_fallback_both_miss_scores_1():
    # candidate: media_type="image", text_length="short"
    # template:  media=["video"] (image -> miss), text_length=["long"] (short -> miss)
    # => media miss + text miss + baseline 1.0 = 1.0
    t = _tpl(
        "carousel-cover",
        "carousel",
        media=["video"],
        text_length=["long"],
    )
    cand = _candidate(media_type="image", text_length="short")
    out = _fallback_scores(cand, [t], "carousel")
    assert out[0]["score"] == 1.0
    assert out[0]["reason"] == "rule-of-thumb: media=miss, text=miss"


def test_fallback_sorted_descending_stable_on_ties():
    # a (full match -> 5), b (text only -> 3), c (full match -> 5, registry-after a)
    a = _tpl("a", "carousel", media=["image"], text_length=["short"])
    b = _tpl("b", "carousel", media=["video"], text_length=["short"])
    c = _tpl("c", "carousel", media=["image"], text_length=["short"])
    cand = _candidate(media_type="image", text_length="short")
    out = _fallback_scores(cand, [a, b, c], "carousel")
    assert [r["template"] for r in out] == ["a", "c", "b"]
    assert [r["score"] for r in out] == [5.0, 5.0, 3.0]
```

- [ ] **Step 2: Run the new tests — expect FAIL.**

```bash
.venv/bin/python -m pytest tests/test_ranking.py -k fallback -v
```
Expected: `ImportError: cannot import name '_fallback_scores'` (collection error on the whole file).

- [ ] **Step 3: Implement `_fallback_scores`.** Append to `scripts/pipeline/ranking.py` (after `hard_filter`). The sort uses a numeric DESCENDING key while preserving registry order for ties — achieved by sorting on `(-score, index)`.

```python
def _fallback_scores(candidate: dict, templates: list[Template], fmt: str) -> list[dict]:
    """Rule-of-thumb derived from each template's `fits` block (spec §3.2).

    For each eligible template, score in [0.0, 5.0]:
        media_pt = 2.0 if candidate["media_type"] in template.fits.media else 0.0
        text_pt  = 2.0 if candidate["text_length"] in template.fits.text_length else 0.0
        base_pt  = 1.0                       # eligible-at-all baseline
        score    = media_pt + text_pt + base_pt     # 1.0 .. 5.0
    reason = "rule-of-thumb: media={hit/miss}, text={hit/miss}"
    Sorted DESCENDING by score; stable on registry order for ties.
    """
    cand_media = candidate.get("media_type")
    cand_text = candidate.get("text_length")

    scored: list[tuple[int, dict]] = []
    for idx, t in enumerate(templates):
        media_hit = cand_media in t.fits.media
        text_hit = cand_text in t.fits.text_length
        media_pt = 2.0 if media_hit else 0.0
        text_pt = 2.0 if text_hit else 0.0
        score = media_pt + text_pt + 1.0
        reason = (
            f"rule-of-thumb: media={'hit' if media_hit else 'miss'}, "
            f"text={'hit' if text_hit else 'miss'}"
        )
        scored.append((idx, {"template": t.name, "score": score, "reason": reason}))

    scored.sort(key=lambda pair: (-pair[1]["score"], pair[0]))
    return [item for _, item in scored]
```

- [ ] **Step 4: Run the tests — expect PASS.**

```bash
.venv/bin/python -m pytest tests/test_ranking.py -v
```
Expected: all tests pass (9 total so far).

- [ ] **Step 5: Commit.**

```bash
git add scripts/pipeline/ranking.py tests/test_ranking.py
git commit -m "ranking: deterministic fits-overlap fallback scorer"
```

---

### Task C.3: the RANK tool schema + prompt builder

**Files**
- Modify: `scripts/pipeline/ranking.py`
- Test: `tests/test_ranking.py`

Define the `RANK_TEMPLATES_TOOL` dict (mirrors `EMIT_VIDEO_DRAFT_TOOL` in `auto_draft.py`) and a pure `_build_rank_prompt(candidate, templates, fmt) -> str` helper. Both are offline/pure so they're cheap to unit-test and keep the Anthropic call (next task) trivially small.

- [ ] **Step 1: Write the failing tests.** Add `_build_rank_prompt` and `RANK_TEMPLATES_TOOL` to the import line at the top of `tests/test_ranking.py`:

```python
from scripts.pipeline.ranking import (
    RANK_TEMPLATES_TOOL,
    _build_rank_prompt,
    _fallback_scores,
    hard_filter,
)
```

Then append:

```python
def test_rank_tool_schema_shape():
    assert RANK_TEMPLATES_TOOL["name"] == "rank_templates"
    schema = RANK_TEMPLATES_TOOL["input_schema"]
    assert schema["required"] == ["rankings"]
    item = schema["properties"]["rankings"]["items"]
    assert item["required"] == ["template", "score", "reason"]
    score = item["properties"]["score"]
    assert score["type"] == "number"
    assert score["minimum"] == 0
    assert score["maximum"] == 5


def test_build_rank_prompt_lists_templates_and_signals():
    a = _tpl("carousel-cover", "carousel", media=["image"], text_length=["short"])
    b = _tpl("carousel-slide", "carousel", media=["video"], text_length=["medium"])
    cand = _candidate(
        title="Big model drop",
        media_type="image",
        text_length="short",
        has_screenshot=True,
        score=321,
        num_comments=44,
        source_handle="r/LocalLLaMA",
    )
    prompt = _build_rank_prompt(cand, [a, b], "carousel")
    # every eligible template name appears
    assert "carousel-cover" in prompt
    assert "carousel-slide" in prompt
    # the chosen format and the post's signals are present
    assert "carousel" in prompt
    assert "Big model drop" in prompt
    assert "image" in prompt
    assert "short" in prompt
    assert "r/LocalLLaMA" in prompt
    assert "321" in prompt
```

- [ ] **Step 2: Run — expect FAIL.**

```bash
.venv/bin/python -m pytest tests/test_ranking.py -k "rank_tool or rank_prompt" -v
```
Expected: `ImportError: cannot import name 'RANK_TEMPLATES_TOOL'` (collection error).

- [ ] **Step 3: Implement the tool schema + prompt builder.** Insert `RANK_TEMPLATES_TOOL` right after the `RANK_MODEL` constant near the top of `scripts/pipeline/ranking.py`, and add `_build_rank_prompt` after `_fallback_scores`. The schema matches contracts.md §6 verbatim.

Add after the `RANK_MODEL = ...` line:

```python
RANK_TEMPLATES_TOOL: dict[str, Any] = {
    "name": "rank_templates",
    "description": "Score each candidate template 0-5 for how well it presents this post.",
    "input_schema": {
        "type": "object",
        "required": ["rankings"],
        "properties": {
            "rankings": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["template", "score", "reason"],
                    "properties": {
                        "template": {
                            "type": "string",
                            "description": "Template name (must be one of the provided eligible names).",
                        },
                        "score": {
                            "type": "number",
                            "minimum": 0,
                            "maximum": 5,
                            "description": "Fit score, 0 (poor) to 5 (ideal).",
                        },
                        "reason": {
                            "type": "string",
                            "description": "One-line rationale, <=15 words.",
                        },
                    },
                },
            },
        },
    },
}
```

Add after `_fallback_scores`:

```python
def _build_rank_prompt(candidate: dict, templates: list[Template], fmt: str) -> str:
    """Build the user message describing the post + eligible templates for Claude."""
    lines: list[str] = []
    lines.append(f"You are choosing the best {fmt} template to present this post.")
    lines.append("")
    lines.append("# Post signals")
    lines.append(f"title: {candidate.get('title', '')}")
    lines.append(f"source: {candidate.get('source_handle', '')}")
    lines.append(f"media_type: {candidate.get('media_type', 'none')}")
    lines.append(f"text_length: {candidate.get('text_length', '')}")
    lines.append(f"has_screenshot: {bool(candidate.get('has_screenshot'))}")
    lines.append(f"score: {int(candidate.get('score') or 0)}")
    lines.append(f"num_comments: {int(candidate.get('num_comments') or 0)}")
    lines.append("")
    lines.append("# Eligible templates")
    for t in templates:
        lines.append(
            f"- {t.name}: best_for={t.fits.best_for!r}, "
            f"media={t.fits.media}, text_length={t.fits.text_length}"
        )
    lines.append("")
    lines.append(
        "Call rank_templates once. Score every template above 0-5 for how well it "
        "presents this post, with a one-line reason each."
    )
    return "\n".join(lines)
```

- [ ] **Step 4: Run — expect PASS.**

```bash
.venv/bin/python -m pytest tests/test_ranking.py -v
```
Expected: all tests pass (11 total so far).

- [ ] **Step 5: Commit.**

```bash
git add scripts/pipeline/ranking.py tests/test_ranking.py
git commit -m "ranking: RANK_TEMPLATES_TOOL schema + offline prompt builder"
```

---

### Task C.4: `rank_templates()` — fallback path (no API key) is deterministic & offline

**Files**
- Modify: `scripts/pipeline/ranking.py`
- Test: `tests/test_ranking.py`

`rank_templates` chooses the path: with `ANTHROPIC_API_KEY` set it calls Claude; otherwise (or on any API error) it uses `_fallback_scores`. This task implements `rank_templates` and tests the **fallback** path with `ANTHROPIC_API_KEY` monkeypatched away, so the test is offline and deterministic. It also asserts the two `report()` calls are emitted in order with the exact stages/pcts from the contract.

- [ ] **Step 1: Write the failing test (fallback path).** Add `rank_templates` to the import line at the top of `tests/test_ranking.py`:

```python
from scripts.pipeline.ranking import (
    RANK_TEMPLATES_TOOL,
    _build_rank_prompt,
    _fallback_scores,
    hard_filter,
    rank_templates,
)
```

Append a small recording `report` helper and the fallback-path tests:

```python
class _Recorder:
    """Stand-in for the Report callback; records (stage, message, pct) tuples."""

    def __init__(self):
        self.calls: list[tuple[str, str, float | None]] = []

    def __call__(self, stage: str, message: str, pct: float | None = None) -> None:
        self.calls.append((stage, message, pct))


def test_rank_templates_uses_fallback_without_api_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    a = _tpl("carousel-cover", "carousel", media=["image"], text_length=["short"])
    b = _tpl("carousel-slide", "carousel", media=["video"], text_length=["long"])
    cand = _candidate(media_type="image", text_length="short")
    rep = _Recorder()

    out = rank_templates(cand, [a, b], "carousel", rep)

    # identical to the deterministic fallback
    assert out == _fallback_scores(cand, [a, b], "carousel")
    # top is the full-match carousel-cover at 5.0
    assert out[0]["template"] == "carousel-cover"
    assert out[0]["score"] == 5.0


def test_rank_templates_emits_report_stages(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    a = _tpl("carousel-cover", "carousel", media=["image"], text_length=["short"])
    cand = _candidate(media_type="image", text_length="short")
    rep = _Recorder()

    rank_templates(cand, [a], "carousel", rep)

    assert rep.calls[0] == ("rank", "scoring 1 templates…", None)
    assert rep.calls[-1] == ("rank", "ranked: carousel-cover (5.0)", 1.0)
```

- [ ] **Step 2: Run — expect FAIL.**

```bash
.venv/bin/python -m pytest tests/test_ranking.py -k rank_templates -v
```
Expected: `ImportError: cannot import name 'rank_templates'` (collection error).

- [ ] **Step 3: Implement `rank_templates` with the fallback path wired and the Claude path behind a helper.** Append to `scripts/pipeline/ranking.py`. The Claude call lives in a separate `_rank_via_api` helper so this task's tests exercise only the offline branch; the helper is only reached when the key exists. Signature matches contracts.md §6 verbatim; the Anthropic call shape mirrors `auto_draft.py` (model id `claude-sonnet-4-5-20250514` verified at `scripts/auto_draft.py:153`, forced `tool_choice` at `scripts/auto_draft.py:157`).

```python
def rank_templates(
    candidate: dict,
    templates: list[Template],     # pass the ALREADY hard-filtered eligible list
    fmt: str,
    report: Report,
) -> list[dict]:
    """Soft rank. Returns a list of dicts, one per eligible template:
        {"template": str, "score": float, "reason": str}   # score in 0.0–5.0
    Sorted DESCENDING by score (UI pre-selects index 0).

    Path:
      - If ANTHROPIC_API_KEY set: one Anthropic call with RANK_TEMPLATES_TOOL
        (tool_choice forced), read tool_use.input["rankings"].
      - Else (or on any API error): _fallback_scores(...) — deterministic.
    Emits report("rank", "scoring N templates…", None) then
    report("rank", "ranked: <top> (<score>)", 1.0).
    Never raises — API failure degrades to fallback.
    """
    report("rank", f"scoring {len(templates)} templates…", None)

    rankings: list[dict] | None = None
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            rankings = _rank_via_api(candidate, templates, fmt)
        except Exception as e:  # any API error -> deterministic fallback
            log.warning("rank_templates API failed, using fallback: %s", e)
            rankings = None

    if rankings is None:
        rankings = _fallback_scores(candidate, templates, fmt)

    if rankings:
        top = rankings[0]
        report("rank", f"ranked: {top['template']} ({top['score']})", 1.0)
    else:
        report("rank", "ranked: (none eligible)", 1.0)
    return rankings


def _rank_via_api(candidate: dict, templates: list[Template], fmt: str) -> list[dict]:
    """Single Anthropic call with the forced RANK tool. Mirrors auto_draft.py.

    Returns the model's rankings, normalized to {template, score, reason} dicts
    restricted to the eligible template names and sorted DESCENDING by score.
    Raises on any error (caller degrades to the deterministic fallback).
    """
    from anthropic import Anthropic

    resp = Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"]).messages.create(
        model=RANK_MODEL,
        max_tokens=1024,
        tools=[RANK_TEMPLATES_TOOL],
        tool_choice={"type": "tool", "name": "rank_templates"},
        messages=[
            {"role": "user", "content": _build_rank_prompt(candidate, templates, fmt)}
        ],
    )
    tool_use = next(b for b in resp.content if b.type == "tool_use")
    raw = tool_use.input["rankings"]

    valid_names = {t.name for t in templates}
    cleaned: list[dict] = []
    for r in raw:
        name = r.get("template")
        if name not in valid_names:
            continue
        cleaned.append(
            {
                "template": name,
                "score": float(r.get("score", 0.0)),
                "reason": str(r.get("reason", "")),
            }
        )
    cleaned.sort(key=lambda d: d["score"], reverse=True)
    return cleaned
```

- [ ] **Step 4: Run — expect PASS.**

```bash
.venv/bin/python -m pytest tests/test_ranking.py -v
```
Expected: all tests pass (13 total so far). Confirm the run made no network call (no `ANTHROPIC_API_KEY` present in env when the suite runs offline).

- [ ] **Step 5: Commit.**

```bash
git add scripts/pipeline/ranking.py tests/test_ranking.py
git commit -m "ranking: rank_templates fallback path + report stages + Claude helper"
```

---

### Task C.5: `rank_templates()` — Claude (API) path with a stubbed Anthropic client

**Files**
- Modify: `tests/test_ranking.py`
- (no `ranking.py` change expected; `_rank_via_api` was implemented in Task C.4)

This task locks the API path's behavior without any network call: monkeypatch `ANTHROPIC_API_KEY` to a dummy value, monkeypatch `anthropic.Anthropic` with a fake whose `.messages.create(...)` returns a fake response carrying a `tool_use` block, and assert `rank_templates` returns the model's rankings (normalized + sorted, unknown names dropped). A second test forces the fake client to raise and asserts graceful degradation to the deterministic fallback. This is pure TDD on already-written code — it proves the branch the offline tests can't reach.

- [ ] **Step 1: Write the failing tests for the API path.** Append to `tests/test_ranking.py`. The fakes mimic the Anthropic SDK shape used in `_rank_via_api` (`resp.content` is a list of blocks with `.type` and `.input`).

```python
class _FakeBlock:
    def __init__(self, type_: str, input_: dict | None = None):
        self.type = type_
        self.input = input_ or {}


class _FakeResp:
    def __init__(self, blocks):
        self.content = blocks


class _FakeMessages:
    def __init__(self, resp=None, exc=None):
        self._resp = resp
        self._exc = exc
        self.create_kwargs = None

    def create(self, **kwargs):
        self.create_kwargs = kwargs
        if self._exc is not None:
            raise self._exc
        return self._resp


class _FakeAnthropic:
    """Captures construction + returns a canned messages object."""

    last_instance = None

    def __init__(self, *, resp=None, exc=None):
        self.messages = _FakeMessages(resp=resp, exc=exc)

    @classmethod
    def factory(cls, *, resp=None, exc=None):
        def _make(api_key):  # signature matches Anthropic(api_key=...)
            inst = cls(resp=resp, exc=exc)
            cls.last_instance = inst
            return inst
        return _make


def test_rank_templates_api_path_returns_model_rankings(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-key")
    a = _tpl("carousel-cover", "carousel")
    b = _tpl("carousel-slide", "carousel")

    tool_block = _FakeBlock(
        "tool_use",
        {
            "rankings": [
                {"template": "carousel-slide", "score": 4.0, "reason": "swipeable"},
                {"template": "carousel-cover", "score": 2.0, "reason": "ok hero"},
                {"template": "ghost-template", "score": 5.0, "reason": "not eligible"},
            ]
        },
    )
    resp = _FakeResp([_FakeBlock("text"), tool_block])

    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", _FakeAnthropic.factory(resp=resp))

    cand = _candidate()
    rep = _Recorder()
    out = rank_templates(cand, [a, b], "carousel", rep)

    # unknown "ghost-template" dropped; sorted DESCENDING by score
    assert [r["template"] for r in out] == ["carousel-slide", "carousel-cover"]
    assert out[0]["score"] == 4.0
    assert out[0]["reason"] == "swipeable"
    # the forced-tool call shape was used
    kwargs = _FakeAnthropic.last_instance.messages.create_kwargs
    assert kwargs["model"] == "claude-sonnet-4-5-20250514"
    assert kwargs["tool_choice"] == {"type": "tool", "name": "rank_templates"}
    # final report reflects the model's top pick
    assert rep.calls[-1] == ("rank", "ranked: carousel-slide (4.0)", 1.0)


def test_rank_templates_api_error_degrades_to_fallback(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy-key")
    a = _tpl("carousel-cover", "carousel", media=["image"], text_length=["short"])
    cand = _candidate(media_type="image", text_length="short")

    import anthropic
    monkeypatch.setattr(
        anthropic,
        "Anthropic",
        _FakeAnthropic.factory(exc=RuntimeError("boom")),
    )

    rep = _Recorder()
    out = rank_templates(cand, [a], "carousel", rep)

    # graceful: identical to the deterministic fallback despite the key being set
    assert out == _fallback_scores(cand, [a], "carousel")
    assert out[0]["score"] == 5.0
```

- [ ] **Step 2: Run — expect PASS immediately** (the implementation from Task C.4 already covers both branches; these tests are the regression net that proves the API path and its error degradation).

```bash
.venv/bin/python -m pytest tests/test_ranking.py -k "api_path or api_error" -v
```
Expected: 2 passed. If either fails, fix `_rank_via_api`/`rank_templates` in `scripts/pipeline/ranking.py` until green — do not weaken the test.

- [ ] **Step 3: Run the full ranking suite — expect PASS.**

```bash
.venv/bin/python -m pytest tests/test_ranking.py -v
```
Expected: all tests pass (15 total).

- [ ] **Step 4: Commit.**

```bash
git add tests/test_ranking.py
git commit -m "ranking: test Claude API path + error-degrades-to-fallback (stubbed client)"
```

---

### Task C.6: integration check — `hard_filter` ➜ `rank_templates` end-to-end (offline)

**Files**
- Modify: `tests/test_ranking.py`

A final wiring test that proves the two-stage flow composes the way Screen 3 will use it: run `hard_filter` to get the eligible list, feed that list into `rank_templates`, and assert rejected templates never appear in the ranked output. This guards the spec §3.2 / D11 guarantee that "an override can never pick a hard-filtered template": only the hard-filtered eligible list is ever passed to the ranker, so the ranked output (and therefore the OptionList Group E builds from it) is a subset of the eligible templates. Offline (no key). This also guards against future drift where someone passes the unfiltered list into the ranker.

- [ ] **Step 1: Write the failing test.** Append to `tests/test_ranking.py`.

```python
def test_filter_then_rank_pipeline_offline(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    # a video template (wrong kind), a media-needing carousel (post has media),
    # and a media-needing carousel for a media-less post variant.
    video = _tpl("diy-style", "video")
    cover = _tpl("carousel-cover", "carousel", media=["image"], text_length=["short"])
    slide = _tpl(
        "carousel-slide",
        "carousel",
        needs_media=True,
        media=["image"],
        text_length=["short"],
    )
    cand = _candidate(media_type="image", text_length="short", has_screenshot=False)

    eligible, rejected = hard_filter(cand, [video, cover, slide], "carousel")
    assert [t.name for t in eligible] == ["carousel-cover", "carousel-slide"]
    assert [t.name for t, _ in rejected] == ["diy-style"]

    rep = _Recorder()
    ranked = rank_templates(cand, eligible, "carousel", rep)

    ranked_names = {r["template"] for r in ranked}
    # the rejected video template is never ranked
    assert "diy-style" not in ranked_names
    assert ranked_names == {"carousel-cover", "carousel-slide"}
    # both full matches score 5.0; registry order breaks the tie
    assert [r["template"] for r in ranked] == ["carousel-cover", "carousel-slide"]
    assert all(r["score"] == 5.0 for r in ranked)
```

- [ ] **Step 2: Run — expect PASS** (composes already-implemented functions; this codifies the contract that the caller must hard-filter first).

```bash
.venv/bin/python -m pytest tests/test_ranking.py -k pipeline_offline -v
```
Expected: 1 passed.

- [ ] **Step 3: Run the full ranking suite once more — expect all green.**

```bash
.venv/bin/python -m pytest tests/test_ranking.py -v
```
Expected: all tests pass (16 total).

- [ ] **Step 4: Commit.**

```bash
git add tests/test_ranking.py
git commit -m "ranking: integration test for hard_filter -> rank_templates flow"
```

---


## Group D — Pipeline Engine


This group builds `scripts/pipeline/engine.py`: the single headless entrypoint that the TUI and `--no-tui` mode both call. It wires together the sources reader (Group C/B), the registry + ranking (Group B), the external libraries `fetch_reddit.py` / `auto_draft.py`, and the three orchestrator subprocesses (`make_carousel.py`, `make_video.py`, `make_simple_video.py`).

**Preconditions (must already exist from earlier groups):**
- **Requires the Group A test harness** (`tests/__init__.py`, `tests/conftest.py`, `pytest.ini`, `scripts/__init__.py`). Group D MUST NOT create or overwrite any of these — per DECISIONS D2. The conftest puts the repo root on `sys.path`, so `import scripts.pipeline...` resolves and pytest is run from the repo root with no `PYTHONPATH=` prefix.
- `scripts/pipeline/__init__.py` exporting `Report = Callable[[str, str, Optional[float]], None]` (Group A/B).
- `scripts/pipeline/state.py` with `ItemState` (fields per CONTRACTS §2: `candidate`, `format=None`, `template=None`, `stage="queued"`, `message=""`, `pct=None`, `last_update=0.0`, `output_dir=None`, `warnings=[]`).
- `scripts/pipeline/registry.py` with `Template`, `TemplateInputs`, `TemplateFits`, `load_templates`.
- `scripts/pipeline/sources.py` with `discover` and `fallback_id`.
- `scripts/fetch_reddit.py` exporting `fetch_post_playwright`, `download_file`, `download_video_ytdlp`; `scripts/auto_draft.py` exporting `draft_from_topic`.
- `textual>=8.2.7`, `pytest>=9.0.3`, `pytest-asyncio>=1.4.0` already installed in `.venv` (per DECISIONS D3 — Group A owns `requirements.txt`; Group D does NOT touch it).

**Import scheme (DECISIONS D1 — binding):** the repo root is on `sys.path`, and ALL project imports use the `scripts.` prefix. **There is NO `sys.path.insert(...)` shim inside `engine.py`.** `engine.py` imports the external libraries the same way `sources.py` does — `from scripts.fetch_reddit import ...` and `from scripts.auto_draft import draft_from_topic` — so `fetch_reddit`/`auto_draft` resolve to a SINGLE module object shared by `engine` and `sources`. This guarantees `monkeypatch.setattr(engine, "fetch_post_playwright", ...)` patches the same underlying function `sources` uses (resolves critic blocker #1).

All paths below are absolute relative to the repo root `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel`. Pytest is invoked from the repo root; the Group A `pytest.ini`/`conftest.py` handle `sys.path`, so commands are plain `.venv/bin/python -m pytest tests/<file>::<test> -v` (NO `PYTHONPATH=` prefix).

---

### Task D.1: Engine module constants + `discover()` thin re-export

Stand up `engine.py` with its module-level path constants, the `CancelledError` exception (used by `produce()` in D.7), and the one-line `discover` delegate. This is the smallest possible vertical slice that imports cleanly and is unit-testable without any external calls.

**Files:**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/engine.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`

**Steps:**

- [ ] **Step 1: Write the failing test for constants + `discover` delegation.**
  Create `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`:
  ```python
  from __future__ import annotations

  from pathlib import Path

  from scripts.pipeline import engine


  def test_path_constants_point_at_repo():
      # REPO_ROOT is two levels up from scripts/pipeline/engine.py
      assert engine.REPO_ROOT.name == "ai-news-shorts-channel"
      assert engine.PYTHON.endswith("/.venv/bin/python")
      assert engine.SCRIPTS == engine.REPO_ROOT / "scripts"
      assert engine.TEMPLATES_DIR == engine.REPO_ROOT / "renderer" / "templates"
      assert engine.AUTOPILOT_OUT == engine.REPO_ROOT / "output" / "autopilot"


  def test_cancelled_error_is_exception():
      assert issubclass(engine.CancelledError, Exception)


  def test_discover_delegates_to_sources(monkeypatch):
      seen = {}

      def fake_discover(sources, report):
          seen["sources"] = sources
          seen["report"] = report
          return [{"id": "x"}]

      monkeypatch.setattr(engine._sources, "discover", fake_discover)
      out = engine.discover({"reddit_subs": ["r/LocalLLaMA"]}, print)
      assert out == [{"id": "x"}]
      assert seen["sources"] == {"reddit_subs": ["r/LocalLLaMA"]}
      assert seen["report"] is print
  ```

- [ ] **Step 2: Run it and watch it FAIL (module does not exist yet).**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py::test_path_constants_point_at_repo -v
  ```
  Expected: `ModuleNotFoundError: No module named 'scripts.pipeline.engine'` (collection error / FAIL).

- [ ] **Step 3: Create `engine.py` with constants, `CancelledError`, and `discover`.**
  Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/engine.py`:
  ```python
  # scripts/pipeline/engine.py
  from __future__ import annotations

  import logging
  import subprocess
  from pathlib import Path

  from . import Report
  from . import sources as _sources

  log = logging.getLogger("pipeline.engine")

  REPO_ROOT = Path(__file__).resolve().parents[2]      # .../ai-news-shorts-channel
  PYTHON = str(REPO_ROOT / ".venv" / "bin" / "python")
  SCRIPTS = REPO_ROOT / "scripts"
  TEMPLATES_DIR = REPO_ROOT / "renderer" / "templates"
  AUTOPILOT_OUT = REPO_ROOT / "output" / "autopilot"   # output/autopilot/<id>/


  class CancelledError(Exception):
      """Raised by produce() when a cancel_event is set mid-render. (spec §5.4)"""


  def discover(sources: dict, report: Report) -> list[dict]:
      """Thin re-export of sources.discover for a single engine entrypoint."""
      return _sources.discover(sources, report)
  ```

- [ ] **Step 4: Run all three tests and watch them PASS.**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py -v
  ```
  Expected: `test_path_constants_point_at_repo PASSED`, `test_cancelled_error_is_exception PASSED`, `test_discover_delegates_to_sources PASSED`.

- [ ] **Step 5: Commit.**
  ```bash
  git add scripts/pipeline/engine.py tests/test_engine_headless.py && git commit -m "engine: path constants + CancelledError + discover() delegate to sources"
  ```

---

### Task D.2: `enrich()` — fetch full post, candidate-id helper, write post.json

Add `enrich()` that resolves a per-item output dir under `output/autopilot/<id>/`, fetches the full post via `fetch_reddit.fetch_post_playwright`, persists the screenshot bytes, writes `post.json`, and reports the `("enrich", "fetching post…", 0.2)` step. Media download and Claude drafting come in the next two tasks (keeps each step small and independently green).

The import block uses the `scripts.` prefix scheme (DECISIONS D1) — **no `sys.path.insert` shim** — so `fetch_post_playwright` / `download_file` / `download_video_ytdlp` / `draft_from_topic` are the SAME module objects `sources.py` imports.

**Files:**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/engine.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`

**Steps:**

- [ ] **Step 1: Write the failing test for the id helper + fetch + post.json.**
  Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`:
  ```python
  import json


  def test_item_output_dir_uses_candidate_id(tmp_path, monkeypatch):
      monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)
      d = engine._item_output_dir({"id": "abc123"})
      assert d == tmp_path / "abc123"
      assert d.is_dir()


  def test_item_output_dir_falls_back_to_url_hash(tmp_path, monkeypatch):
      monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)
      d = engine._item_output_dir({"url": "https://x.com/post/1"})
      # sha1(url)[:12] from sources.fallback_id
      assert d.parent == tmp_path
      assert len(d.name) == 12


  def test_enrich_fetches_and_writes_post_json(tmp_path, monkeypatch):
      monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)

      def fake_fetch(url):
          return {
              "title": "Hello",
              "selftext": "Body text",
              "permalink": "/r/x/comments/abc123/hi/",
              "is_video": False,
              "is_gallery": False,
              "media_url": "",
              "gallery_urls": [],
              "_screenshot_bytes": b"PNGBYTES",
          }

      monkeypatch.setattr(engine, "fetch_post_playwright", fake_fetch)
      # stub later stages so this test only exercises the fetch slice
      monkeypatch.setattr(engine, "_download_media", lambda fp, od, rep, warnings=None: None)
      monkeypatch.setattr(engine, "_draft", lambda c, fp, rep: {"hook": "h"})

      stages = []
      c = {"id": "abc123", "url": "https://reddit.com/r/x/comments/abc123/hi/",
           "title": "Hello", "body": "Body text"}
      out = engine.enrich(c, "carousel", lambda s, m, p=None: stages.append((s, m, p)))

      out_dir = tmp_path / "abc123"
      assert out["screenshot"] == str(out_dir / "screenshot.png")
      assert (out_dir / "screenshot.png").read_bytes() == b"PNGBYTES"
      saved = json.loads((out_dir / "post.json").read_text())
      assert saved["title"] == "Hello"
      assert "_screenshot_bytes" not in saved  # popped before serialization
      assert ("enrich", "fetching post…", 0.2) in stages
  ```

- [ ] **Step 2: Run the new tests and watch them FAIL.**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py::test_enrich_fetches_and_writes_post_json -v
  ```
  Expected: `AttributeError: module 'scripts.pipeline.engine' has no attribute 'enrich'` (FAIL).

- [ ] **Step 3: Add imports (D1 scheme), `_item_output_dir`, and the fetch slice of `enrich`.**
  Edit `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/engine.py`. Replace the import block at the top:
  ```python
  # scripts/pipeline/engine.py
  from __future__ import annotations

  import logging
  import subprocess
  from pathlib import Path

  from . import Report
  from . import sources as _sources
  ```
  with (DECISIONS D1 — `scripts.` prefix, NO `sys.path.insert`):
  ```python
  # scripts/pipeline/engine.py
  from __future__ import annotations

  import json
  import logging
  import shutil
  import subprocess
  import threading
  from pathlib import Path

  from . import Report
  from . import sources as _sources
  from .sources import fallback_id
  from scripts.fetch_reddit import (
      fetch_post_playwright,
      download_file,
      download_video_ytdlp,
  )
  from scripts.auto_draft import draft_from_topic
  ```
  Then append after the `discover` function:
  ```python
  def _item_output_dir(candidate: dict) -> Path:
      """Resolve (and create) output/autopilot/<id>/ for this candidate.

      Uses candidate["id"] if present, else a sha1 of its url (fallback_id),
      else the literal "unknown".
      """
      ident = candidate.get("id") or (
          fallback_id(candidate["url"]) if candidate.get("url") else "unknown"
      )
      out_dir = AUTOPILOT_OUT / ident
      out_dir.mkdir(parents=True, exist_ok=True)
      return out_dir


  def enrich(candidate: dict, fmt: str, report: Report) -> dict:
      """Fetch full post -> download media -> Claude draft. Returns the candidate
      MUTATED/augmented with enrichment, ready for produce()."""
      candidate.setdefault("warnings", [])
      out_dir = _item_output_dir(candidate)
      candidate["output_dir"] = str(out_dir)

      report("enrich", "fetching post…", 0.2)
      full_post = fetch_post_playwright(candidate.get("url", "")) or {}

      screenshot_bytes = full_post.pop("_screenshot_bytes", None)
      candidate["screenshot"] = None
      if screenshot_bytes:
          ss_path = out_dir / "screenshot.png"
          ss_path.write_bytes(screenshot_bytes)
          candidate["screenshot"] = str(ss_path)

      candidate["full_post"] = full_post
      (out_dir / "post.json").write_text(
          json.dumps(full_post, indent=2, ensure_ascii=False), encoding="utf-8"
      )

      candidate["media_path"] = _download_media(
          full_post, out_dir, report, warnings=candidate["warnings"]
      )
      candidate["draft"] = _draft(candidate, full_post, report)

      (out_dir / "enriched.json").write_text(
          json.dumps(
              {k: v for k, v in candidate.items() if k != "raw"},
              indent=2, ensure_ascii=False, default=str,
          ),
          encoding="utf-8",
      )
      report("enrich", "enriched", 1.0)
      return candidate
  ```
  > `_download_media` and `_draft` are stubbed by the test in this task and implemented in D.3 and D.4. Defining `enrich` to call them now keeps the contract stable across tasks. Note `_download_media` is called with the `warnings=` keyword from the start (its full signature lands in D.3), so no later re-wiring step is needed.

- [ ] **Step 4: Run and watch the fetch-slice tests PASS.**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py -k "item_output_dir or fetches_and_writes" -v
  ```
  Expected: `test_item_output_dir_uses_candidate_id PASSED`, `test_item_output_dir_falls_back_to_url_hash PASSED`, `test_enrich_fetches_and_writes_post_json PASSED`.

- [ ] **Step 5: Commit.**
  ```bash
  git add scripts/pipeline/engine.py tests/test_engine_headless.py && git commit -m "engine: enrich() fetch slice — output dir, screenshot, post.json"
  ```

---

### Task D.3: `_download_media()` — image/gallery download + video-DL-failure WARNING

Implement media download as a helper that mirrors the old `autopilot.enrich_post` logic but treats a failed video download as a **warning, not an error** (per CONTRACTS §7 and spec §5.4). It reports `("enrich", "downloading media…", 0.5)` and returns the local media path (or `None`).

**Files:**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/engine.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`

**Steps:**

- [ ] **Step 1: Write failing tests for image success, video success, and video failure→warning.**
  Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`:
  ```python
  def test_download_media_image(tmp_path, monkeypatch):
      out_dir = tmp_path
      calls = []

      def fake_download_file(url, dest):
          dest.parent.mkdir(parents=True, exist_ok=True)
          dest.write_bytes(b"img")
          calls.append((url, dest))
          return dest

      monkeypatch.setattr(engine, "download_file", fake_download_file)
      full_post = {"is_video": False, "is_gallery": False,
                   "media_url": "https://i.redd.it/x.jpg", "gallery_urls": []}
      stages = []
      path = engine._download_media(full_post, out_dir,
                                    lambda s, m, p=None: stages.append((s, m, p)))
      assert path == str(out_dir / "media" / "01.jpg")
      assert calls[0][0] == "https://i.redd.it/x.jpg"
      assert ("enrich", "downloading media…", 0.5) in stages


  def test_download_media_video_success(tmp_path, monkeypatch):
      out_dir = tmp_path

      def fake_ytdlp(url, dest_dir):
          dest_dir.mkdir(parents=True, exist_ok=True)
          f = dest_dir / "01.mp4"
          f.write_bytes(b"vid")
          return f

      monkeypatch.setattr(engine, "download_video_ytdlp", fake_ytdlp)
      full_post = {"is_video": True, "is_gallery": False,
                   "permalink": "/r/x/comments/abc/hi/", "media_url": "",
                   "gallery_urls": []}
      warnings: list[str] = []
      path = engine._download_media(full_post, out_dir, print, warnings=warnings)
      assert path == str(out_dir / "media" / "01.mp4")
      assert warnings == []


  def test_download_media_video_failure_is_warning(tmp_path, monkeypatch):
      out_dir = tmp_path
      monkeypatch.setattr(engine, "download_video_ytdlp", lambda url, dd: None)
      full_post = {"is_video": True, "is_gallery": False,
                   "permalink": "/r/x/comments/abc/hi/", "media_url": "",
                   "gallery_urls": []}
      warnings: list[str] = []
      path = engine._download_media(full_post, out_dir, print, warnings=warnings)
      assert path is None
      assert warnings == ["video couldn't download — used screenshot"]
  ```

- [ ] **Step 2: Run them and watch them FAIL.**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py -k "download_media" -v
  ```
  Expected: `AttributeError: module 'scripts.pipeline.engine' has no attribute '_download_media'` (FAIL).

- [ ] **Step 3: Implement `_download_media`.**
  Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/engine.py`:
  ```python
  def _download_media(full_post: dict, out_dir: Path, report: Report,
                      warnings: list[str] | None = None) -> str | None:
      """Download the post's primary media into <out_dir>/media/. Returns the
      local path of the first downloaded file, or None.

      Video-download failure is a WARNING, not an error: appends
      "video couldn't download — used screenshot" to `warnings` and returns None
      so enrich() falls back to the screenshot. (spec §5.4)
      """
      report("enrich", "downloading media…", 0.5)
      media_dir = out_dir / "media"
      media_dir.mkdir(parents=True, exist_ok=True)

      if full_post.get("is_video"):
          permalink = full_post.get("permalink", "")
          vid_url = f"https://www.reddit.com{permalink}" if permalink else ""
          result = download_video_ytdlp(vid_url, media_dir)
          if result is None:
              if warnings is not None:
                  warnings.append("video couldn't download — used screenshot")
              log.warning("video download failed; using screenshot fallback")
              return None
          return str(result)

      if full_post.get("is_gallery") and full_post.get("gallery_urls"):
          first: str | None = None
          for i, img_url in enumerate(full_post["gallery_urls"], 1):
              ext = Path(img_url.split("?")[0]).suffix or ".jpg"
              dest = media_dir / f"{i:02d}{ext}"
              try:
                  download_file(img_url, dest)
                  if first is None:
                      first = str(dest)
              except Exception as e:  # noqa: BLE001 — non-fatal per-image
                  log.warning("gallery image %d failed: %s", i, e)
          return first

      media_url = full_post.get("media_url")
      if media_url:
          ext = Path(media_url.split("?")[0]).suffix or ".jpg"
          dest = media_dir / f"01{ext}"
          try:
              download_file(media_url, dest)
              return str(dest)
          except Exception as e:  # noqa: BLE001 — non-fatal
              log.warning("image download failed: %s", e)
              return None

      return None
  ```
  > `enrich()` (D.2) already passes `warnings=candidate["warnings"]` into this helper, so no extra wiring step is required here.

- [ ] **Step 4: Run the download tests and the prior enrich test; watch them PASS.**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py -k "download_media or fetches_and_writes" -v
  ```
  Expected: all 4 PASS (image, video success, video failure→warning, enrich fetch slice — the enrich test still stubs `_download_media`, so it stays green).

- [ ] **Step 5: Commit.**
  ```bash
  git add scripts/pipeline/engine.py tests/test_engine_headless.py && git commit -m "engine: _download_media() — image/gallery/video, video DL failure is a warning"
  ```

---

### Task D.4: `_draft()` — Claude draft via auto_draft, never raises

Implement the drafting helper that builds a topic string from the candidate + fetched post and calls `auto_draft.draft_from_topic`. It reports `("enrich", "drafting copy…", 0.8)`. A draft failure degrades to a minimal fallback dict (never raises) so a flaky Claude call cannot kill enrichment. `draft_from_topic(topic, text=None)` is verified in `scripts/auto_draft.py:208`; the draft fields it produces (`hook`, `headline`, `body_bullets`, `commentary`, `voiceover_script`, `cta`, `voiceover_duration_sec`, `section_labels`, `key_stat`, `emphasis_words`) are consumed by `_write_config` in D.6.

**Files:**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/engine.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`

**Steps:**

- [ ] **Step 1: Write failing tests for draft success and draft-failure fallback.**
  Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`:
  ```python
  def test_draft_success(monkeypatch):
      seen = {}

      def fake_draft(topic, text=None):
          seen["topic"] = topic
          seen["text"] = text
          return {"hook": "BIG NEWS", "headline": "X"}

      monkeypatch.setattr(engine, "draft_from_topic", fake_draft)
      stages = []
      candidate = {"title": "New model drops", "body": "details here"}
      full_post = {"selftext": "long body", "subreddit": "LocalLLaMA"}
      draft = engine._draft(candidate, full_post,
                            lambda s, m, p=None: stages.append((s, m, p)))
      assert draft == {"hook": "BIG NEWS", "headline": "X"}
      assert "New model drops" in seen["topic"]
      assert ("enrich", "drafting copy…", 0.8) in stages


  def test_draft_failure_returns_fallback(monkeypatch):
      def boom(topic, text=None):
          raise RuntimeError("no api key")

      monkeypatch.setattr(engine, "draft_from_topic", boom)
      candidate = {"title": "A long enough title for fallback", "body": ""}
      draft = engine._draft(candidate, {}, print)
      assert draft["hook"] == "A long enough title for fallback"[:60]
      assert draft["headline"] == "A long enough title for fallback"[:30]
      assert "error" in draft
  ```

- [ ] **Step 2: Run and watch FAIL.**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py -k "draft_success or draft_failure" -v
  ```
  Expected: `AttributeError: module 'scripts.pipeline.engine' has no attribute '_draft'` (FAIL).

- [ ] **Step 3: Implement `_draft`.**
  Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/engine.py`:
  ```python
  def _draft(candidate: dict, full_post: dict, report: Report) -> dict:
      """Call auto_draft.draft_from_topic with a topic built from the candidate
      + fetched post. Never raises — on failure returns a minimal fallback dict.
      """
      report("enrich", "drafting copy…", 0.8)
      title = candidate.get("title") or full_post.get("title", "")
      sub = full_post.get("subreddit") or candidate.get("source_handle", "")
      text = full_post.get("selftext") or candidate.get("body", "") or None

      topic = title
      if sub:
          topic += f"\n\nContext: post from r/{sub}"
      if text:
          topic += f"\n\nPost body:\n{text[:2000]}"

      try:
          return draft_from_topic(topic, text)
      except Exception as e:  # noqa: BLE001 — degrade, never kill enrich
          log.warning("AI draft failed: %s", e)
          return {"error": str(e), "hook": title[:60], "headline": title[:30]}
  ```

- [ ] **Step 4: Run the draft tests; watch them PASS.**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py -k "draft" -v
  ```
  Expected: `test_draft_success PASSED`, `test_draft_failure_returns_fallback PASSED`.

- [ ] **Step 5: Commit.**
  ```bash
  git add scripts/pipeline/engine.py tests/test_engine_headless.py && git commit -m "engine: _draft() — Claude draft via auto_draft, fallback on failure"
  ```

---

### Task D.5: `_brand_key()` + `_build_command()` — orchestrator command construction

Add the pure command-builder that turns a `Template` into the exact subprocess argv per CONTRACTS §7/§8 and DECISIONS D6/D7. This covers all three orchestrators:
- `make_carousel.py` — `--config C --output OUT [--ratio R]`, plus `--static`/`--slide`/`--screenshot` kind flags (cover = no kind flag).
- `make_video.py` — `--config C --template <name> --output-dir OUT` (verified CLI at `scripts/make_video.py:545-557`; `--output-dir` overrides config `output_dir`).
- `make_simple_video.py` — **VERIFIED** (DECISIONS D6) at `scripts/make_simple_video.py:209-219`: its CLI is `--config --screenshot --music --duration --template --output --verbose`. It **uses `--output`** (NOT `--output-dir`) and **DOES accept `--template`**, and reads `template`/`screenshot`/`music`/`duration` from the config when the flag is absent (`make_simple_video.py:240-243`). The Contracts §8 "no --template flag" note is WRONG; we pass `--output OUT --template <name>` explicitly.

Also add the source→brand-registry-key mapper used by the video config. Verified brand keys from `assets/brands/_registry.json`: `anthropic`, `google`, `openai`, `meta`, `mistral`, `xai`, `_default`.

**Files:**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/engine.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`

**Steps:**

- [ ] **Step 1: Write failing tests for each orchestrator's command + brand mapping.**
  Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`:
  ```python
  from scripts.pipeline.registry import Template, TemplateFits, TemplateInputs


  def _tmpl(name, kind, orch, carousel_kind=None, ratios=None):
      return Template(
          name=name, kind=kind, orchestrator=orch,
          ratios=ratios or [], fits=TemplateFits(), inputs=TemplateInputs(),
          path=Path("renderer/templates") / name, carousel_kind=carousel_kind,
      )


  def test_build_command_carousel_cover(tmp_path):
      t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
      cfg = tmp_path / "cover.yaml"
      cmd = engine._build_command(t, cfg, tmp_path / "out", "square")
      assert cmd[0] == engine.PYTHON
      assert cmd[1] == str(engine.SCRIPTS / "make_carousel.py")
      assert "--config" in cmd and str(cfg) in cmd
      assert "--output" in cmd and str(tmp_path / "out") in cmd
      assert "--ratio" in cmd and "square" in cmd
      # cover has NO kind flag
      assert "--static" not in cmd and "--slide" not in cmd and "--screenshot" not in cmd


  def test_build_command_carousel_kinds(tmp_path):
      cfg = tmp_path / "c.yaml"
      out = tmp_path / "out"
      assert "--static" in engine._build_command(
          _tmpl("carousel-static", "carousel", "make_carousel.py", "static"), cfg, out, None)
      assert "--slide" in engine._build_command(
          _tmpl("carousel-slide", "carousel", "make_carousel.py", "slide"), cfg, out, None)
      assert "--screenshot" in engine._build_command(
          _tmpl("carousel-screenshot", "carousel", "make_carousel.py", "screenshot"), cfg, out, None)


  def test_build_command_video(tmp_path):
      t = _tmpl("diy-style", "video", "make_video.py")
      cfg = tmp_path / "v.yaml"
      out = tmp_path / "out"
      cmd = engine._build_command(t, cfg, out, "vertical")
      assert cmd[1] == str(engine.SCRIPTS / "make_video.py")
      assert "--template" in cmd and "diy-style" in cmd
      # one output dir per item: --output-dir is OUT itself (no video_output split)
      assert "--output-dir" in cmd and str(out) in cmd
      # make_video has no --ratio flag
      assert "--ratio" not in cmd


  def test_build_command_simple_video(tmp_path):
      t = _tmpl("simple-fade", "video", "make_simple_video.py")
      cfg = tmp_path / "s.yaml"
      out = tmp_path / "out"
      cmd = engine._build_command(t, cfg, out, "vertical")
      assert cmd[1] == str(engine.SCRIPTS / "make_simple_video.py")
      # VERIFIED (D6): make_simple_video.py uses --output (NOT --output-dir)
      # and DOES accept --template. No carousel kind flags.
      assert "--output" in cmd and str(out) in cmd
      assert "--output-dir" not in cmd
      assert "--template" in cmd and "simple-fade" in cmd
      assert "--static" not in cmd and "--slide" not in cmd and "--screenshot" not in cmd


  def test_brand_key_mapping():
      assert engine._brand_key("r/LocalLLaMA") == "_default"
      assert engine._brand_key("Anthropic ships Claude") == "anthropic"
      assert engine._brand_key("OpenAI GPT-5") == "openai"
      assert engine._brand_key("Google Gemini update") == "google"
      assert engine._brand_key("Meta releases Llama") == "meta"
      assert engine._brand_key("Mistral large drops") == "mistral"
      assert engine._brand_key("xAI Grok update") == "xai"
      assert engine._brand_key("") == "_default"


  def test_brand_key_no_substring_false_positives():
      # Word-boundary matching: brand keys must NOT match inside larger words.
      assert engine._brand_key("a metaphor for scaling") == "_default"  # not "meta"
      assert engine._brand_key("the googleplex tour") == "_default"     # not "google"
      assert engine._brand_key("openairlock testing") == "_default"     # not "openai"
  ```

- [ ] **Step 2: Run and watch FAIL.**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py -k "build_command or brand_key" -v
  ```
  Expected: `AttributeError: module 'scripts.pipeline.engine' has no attribute '_build_command'` (FAIL).

- [ ] **Step 3: Implement `_brand_key` and `_build_command`.**
  First add `import re` to the stdlib imports and the `Template` import at the top of the file — change:
  ```python
  import json
  import logging
  import shutil
  import subprocess
  import threading
  from pathlib import Path
  ```
  to:
  ```python
  import json
  import logging
  import re
  import shutil
  import subprocess
  import threading
  from pathlib import Path
  ```
  and change:
  ```python
  from .sources import fallback_id
  ```
  to:
  ```python
  from .sources import fallback_id
  from .registry import Template
  ```
  Then append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/engine.py`:
  ```python
  # Known brand registry keys (assets/brands/_registry.json). Matched against
  # candidate text on WORD boundaries (see _brand_key) so a key never matches
  # inside an unrelated word; default is "_default".
  _BRAND_KEYS = ("anthropic", "google", "openai", "meta", "mistral", "xai")


  def _brand_key(text: str) -> str:
      """Map free text (title/subreddit) to a brand key in
      assets/brands/_registry.json. Returns "_default" when nothing matches.

      Matches on whole words, not substrings: tokenize on non-alphanumerics so
      "meta" does NOT match inside "metaphor" and "xai" does NOT match inside an
      unrelated word. (Substring matching mislabels the brand → wrong accent/logo.)
      """
      words = set(re.split(r"[^a-z0-9]+", (text or "").lower()))
      for key in _BRAND_KEYS:
          if key in words:
              return key
      return "_default"


  def _build_command(template: Template, config_path: Path, out_dir: Path,
                     ratio: str | None) -> list[str]:
      base = [PYTHON, str(SCRIPTS / template.orchestrator),
              "--config", str(config_path)]
      if template.orchestrator == "make_carousel.py":
          base += ["--output", str(out_dir)]
          if template.carousel_kind == "slide":
              base += ["--slide"]
          elif template.carousel_kind == "screenshot":
              base += ["--screenshot"]
          elif template.carousel_kind == "static":
              base += ["--static"]
          # carousel_kind == "cover" -> no kind flag (default)
          if ratio:
              base += ["--ratio", ratio]
      elif template.orchestrator == "make_video.py":
          # --output-dir is the item dir itself (one output dir per item — D7).
          base += ["--template", template.name, "--output-dir", str(out_dir)]
          # diy-style / news-reel auto-draft by default
      elif template.orchestrator == "make_simple_video.py":
          # VERIFIED CLI (D6): --output (NOT --output-dir), DOES accept --template.
          base += ["--output", str(out_dir), "--template", template.name]
      return base
  ```

- [ ] **Step 4: Run the command-builder tests; watch them PASS.**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py -k "build_command or brand_key" -v
  ```
  Expected: all PASS (carousel cover, carousel kinds, video, simple-video, brand mapping, brand no-substring-false-positives).

- [ ] **Step 5: Verify `make_simple_video.py` honors the config `template:` key (resolves Contracts §8 [VERIFY]).**
  Confirm the verified CLI parses `--config` and reads `template`/`screenshot`/`music`/`duration` from it (per DECISIONS D6, `scripts/make_simple_video.py:240-243`). Spot-check the parser without rendering:
  ```bash
  .venv/bin/python scripts/make_simple_video.py --help
  ```
  Expected: the help output lists `--config`, `--screenshot`, `--music`, `--duration`, `--template`, `--output`, `--verbose` (confirming `--output`, not `--output-dir`, and that `--template` exists). This anchors `_build_command`/`_write_config` to the real CLI. (No fixture render is needed — D.6 writes a config with `screenshot`/`music`/`duration`/`template` so a config-only invocation supplies every required key; `make_simple_video.py:245-250` errors if `screenshot` or `music` is missing.)

- [ ] **Step 6: Commit.**
  ```bash
  git add scripts/pipeline/engine.py tests/test_engine_headless.py && git commit -m "engine: _build_command() + _brand_key() — orchestrator argv per verified CLI (D6/D7)"
  ```

---

### Task D.6: `_write_config()` — generate the orchestrator config YAML per kind

Add the helper that writes the generated config file `produce()` feeds to the orchestrator. Per CONTRACTS §7 and DECISIONS D7/D9:
- **carousel**: writes `slides_dir`/`music`/`duration`/`ratio`/`brand{...}` plus a `cover{headline,hook}` (cover/static) or `slide{body}` (slide) block (screenshot kind writes no content block). The carousel cover **headline sources from `draft["headline"]` first** (DECISIONS D9): `headline = (draft.get("headline") or draft.get("hook") or candidate["title"])[:80]`, then `.upper()` (carousel-cover expects condensed caps). Copies the cover media into `slides_dir` as `01.<ext>`.
- **video** (`make_video.py`): writes `topic`/`screenshot`/`brand`/`text`/`voice`/`music_mood`/`duration_target`/`template`/`output_dir`. **One output dir per item (D7)**: `output_dir` is written as `str(out_dir)` to match the `--output-dir <out_dir>` flag (fixes the dead `video_output` split — issue minor #4).
- **simple-video** (`make_simple_video.py`): writes `screenshot`/`music`/`duration`/`template`. `make_simple_video.py` **requires** `music` (returns exit 2 if absent, `make_simple_video.py:248-250`), so `_write_config` always writes a `music` key.

**Files:**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/engine.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`

**Steps:**

- [ ] **Step 1: Write failing tests for carousel-cover, carousel-slide, carousel-screenshot, video, and simple-video config writing.**
  Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`:
  ```python
  import yaml


  def _candidate_with_media(tmp_path, fmt):
      media = tmp_path / "src.jpg"
      media.write_bytes(b"img")
      return {
          "id": "abc", "title": "Anthropic ships Claude", "body": "body copy",
          "source_handle": "r/LocalLLaMA", "url": "https://x/abc",
          "media_path": str(media), "screenshot": None,
          "draft": {"hook": "swipe", "headline": "Claude Ships",
                    "body_bullets": ["one", "two"], "cta": "SWIPE FOR MORE →"},
          "format": fmt, "warnings": [],
      }


  def test_write_config_carousel_cover_headline_from_draft(tmp_path):
      t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
      c = _candidate_with_media(tmp_path, "carousel")
      cfg = engine._write_config(c, t, "carousel", tmp_path, "square")
      data = yaml.safe_load(cfg.read_text())
      assert Path(data["slides_dir"]).is_dir()
      assert (Path(data["slides_dir"]) / "01.jpg").read_bytes() == b"img"
      assert data["ratio"] == "square"
      # D9: headline sources from draft["headline"], NOT draft["hook"], uppercased
      assert data["cover"]["headline"] == "CLAUDE SHIPS"
      assert data["cover"]["hook"] == "SWIPE FOR MORE →"
      assert "slide" not in data


  def test_write_config_carousel_cover_headline_falls_back(tmp_path):
      t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
      c = _candidate_with_media(tmp_path, "carousel")
      c["draft"] = {"hook": "just a hook"}  # no headline -> fall back to hook
      cfg = engine._write_config(c, t, "carousel", tmp_path, "square")
      data = yaml.safe_load(cfg.read_text())
      assert data["cover"]["headline"] == "JUST A HOOK"


  def test_write_config_carousel_slide(tmp_path):
      t = _tmpl("carousel-slide", "carousel", "make_carousel.py", "slide")
      c = _candidate_with_media(tmp_path, "carousel")
      cfg = engine._write_config(c, t, "carousel", tmp_path, "portrait")
      data = yaml.safe_load(cfg.read_text())
      assert "slide" in data and "body" in data["slide"]
      assert "cover" not in data


  def test_write_config_carousel_total_slides_wired(tmp_path):
      # The slide count chosen on Screen 3 (candidate["_total_slides"]) must land
      # in the generated carousel config so make_carousel.py draws the right dots.
      t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
      c = _candidate_with_media(tmp_path, "carousel")
      c["_total_slides"] = 6
      cfg = engine._write_config(c, t, "carousel", tmp_path, "square")
      data = yaml.safe_load(cfg.read_text())
      assert data["total_slides"] == 6


  def test_write_config_carousel_no_total_slides_key_when_absent(tmp_path):
      # When Screen 3 didn't set a count, no total_slides key is written (the
      # orchestrator falls back to counting slide files).
      t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
      c = _candidate_with_media(tmp_path, "carousel")
      cfg = engine._write_config(c, t, "carousel", tmp_path, "square")
      data = yaml.safe_load(cfg.read_text())
      assert "total_slides" not in data


  def test_write_config_carousel_screenshot_no_content(tmp_path):
      t = _tmpl("carousel-screenshot", "carousel", "make_carousel.py", "screenshot")
      c = _candidate_with_media(tmp_path, "carousel")
      cfg = engine._write_config(c, t, "carousel", tmp_path, None)
      data = yaml.safe_load(cfg.read_text())
      assert "cover" not in data and "slide" not in data


  def test_write_config_video(tmp_path):
      t = _tmpl("diy-style", "video", "make_video.py")
      c = _candidate_with_media(tmp_path, "video")
      cfg = engine._write_config(c, t, "video", tmp_path, "vertical")
      data = yaml.safe_load(cfg.read_text())
      assert data["topic"] == "Anthropic ships Claude"
      assert data["template"] == "diy-style"
      assert data["brand"] == "anthropic"   # mapped from title
      assert data["voice"] == "af_alloy"
      assert data["duration_target"] == 35
      assert data["screenshot"] == c["media_path"]
      # one output dir per item (D7): config output_dir == the item dir itself
      assert data["output_dir"] == str(tmp_path)


  def test_write_config_simple_video(tmp_path):
      t = _tmpl("simple-fade", "video", "make_simple_video.py")
      c = _candidate_with_media(tmp_path, "video")
      cfg = engine._write_config(c, t, "video", tmp_path, "vertical")
      data = yaml.safe_load(cfg.read_text())
      assert data["template"] == "simple-fade"
      assert data["screenshot"] == c["media_path"]
      assert "duration" in data
      # make_simple_video.py REQUIRES music (exit 2 otherwise) — always written
      assert "music" in data
  ```

- [ ] **Step 2: Run and watch FAIL.**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py -k "write_config" -v
  ```
  Expected: `AttributeError: module 'scripts.pipeline.engine' has no attribute '_write_config'` (FAIL).

- [ ] **Step 3: Implement `_write_config` (and an `import yaml` at the top).**
  At the top of `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/engine.py`, change:
  ```python
  import json
  import logging
  import shutil
  import subprocess
  import threading
  from pathlib import Path
  ```
  to:
  ```python
  import json
  import logging
  import shutil
  import subprocess
  import threading
  from pathlib import Path

  import yaml
  ```
  Append at the end of the file:
  ```python
  def _cover_media(candidate: dict) -> str | None:
      """Pick the cover media: downloaded media first, else the screenshot."""
      return candidate.get("media_path") or candidate.get("screenshot")


  def _write_config(candidate: dict, template: Template, fmt: str,
                    out_dir: Path, ratio: str | None) -> Path:
      """Write the orchestrator config YAML into out_dir and return its path.
      Also stages cover media into a slides_dir for carousel templates."""
      draft = candidate.get("draft") or {}
      title = candidate.get("title", "")

      if template.orchestrator == "make_carousel.py":
          slides_dir = out_dir / "slides"
          slides_dir.mkdir(parents=True, exist_ok=True)
          cover = _cover_media(candidate)
          if cover and Path(cover).exists():
              ext = Path(cover).suffix or ".jpg"
              shutil.copyfile(cover, slides_dir / f"01{ext}")
          config: dict = {
              "slides_dir": str(slides_dir),
              "music": candidate.get("music", ""),
              "duration": int(candidate.get("duration", 5)),
              "ratio": ratio or "square",
              "brand": {
                  "name": candidate.get("brand_name", "AI News"),
                  "accent_color": candidate.get("accent_color", "#22D3EE"),
                  "logo": candidate.get("logo", ""),
                  "handle": candidate.get("handle", "@evolving.ai"),
                  "verified": bool(candidate.get("verified", True)),
              },
          }
          # Slide count chosen on Screen 3 (stored as candidate["_total_slides"] by
          # AutopilotApp.setup_confirmed). make_carousel.py reads `total_slides` to
          # draw the right number of carousel dots; only write it when present so the
          # orchestrator's own default (count of slide files) still applies otherwise.
          total_slides = candidate.get("_total_slides")
          if total_slides is not None:
              config["total_slides"] = int(total_slides)
          if template.carousel_kind in ("cover", "static"):
              # D9: prefer the draft's headline field; fall back to hook, then title.
              headline = (draft.get("headline") or draft.get("hook") or title)[:80]
              config["cover"] = {
                  "headline": headline.upper(),  # carousel-cover expects condensed caps
                  "hook": draft.get("cta", "SWIPE FOR MORE →"),
              }
          elif template.carousel_kind == "slide":
              body = draft.get("body_bullets") or [draft.get("headline") or title]
              config["slide"] = {"body": body}
          # screenshot kind -> no content block
          config_path = out_dir / "carousel_config.yaml"

      elif template.orchestrator == "make_video.py":
          screenshot = candidate.get("media_path") or candidate.get("screenshot") or ""
          config = {
              "topic": title,
              "screenshot": screenshot,
              "brand": _brand_key(f"{title} {candidate.get('source_handle', '')}"),
              "text": candidate.get("body", ""),
              "voice": candidate.get("voice", "af_alloy"),
              "music_mood": candidate.get("music_mood", "neutral"),
              "duration_target": int(candidate.get("duration_target", 35)),
              "template": template.name,
              # One output dir per item (D7): matches --output-dir <out_dir>.
              "output_dir": str(out_dir),
          }
          config_path = out_dir / "video_config.yaml"

      else:  # make_simple_video.py
          screenshot = candidate.get("media_path") or candidate.get("screenshot") or ""
          # make_simple_video.py REQUIRES `music` (exit 2 otherwise); always write it.
          config = {
              "screenshot": screenshot,
              "music": candidate.get("music", ""),
              "duration": int(candidate.get("duration", 20)),
              "template": template.name,
          }
          config_path = out_dir / "simple_config.yaml"

      config_path.write_text(yaml.dump(config, default_flow_style=False),
                             encoding="utf-8")
      return config_path
  ```

- [ ] **Step 4: Run the config tests; watch them PASS.**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py -k "write_config" -v
  ```
  Expected: all 8 PASS (cover-from-draft, cover-fallback, slide, total_slides-wired, no-total_slides-when-absent, screenshot, video, simple-video).

- [ ] **Step 5: Commit.**
  ```bash
  git add scripts/pipeline/engine.py tests/test_engine_headless.py && git commit -m "engine: _write_config() — per-orchestrator config YAML, headline from draft (D9), single output dir (D7)"
  ```

---

### Task D.7: `produce()` — run subprocess, forward stdout, cancel kills the child, raise on non-zero exit

Implement the public `produce()` that accepts either an `ItemState` or a raw candidate dict, writes the config, builds the command, runs the orchestrator as a `subprocess.Popen` with stdout forwarded line-by-line through `report("produce", line, None)`, and returns the output `Path`. A non-zero exit raises `RuntimeError` (so the batch worker flips the item to `error`).

Per DECISIONS D8 (spec §5.4 closure — Group D owns produce()+cancel_event): `produce()` accepts an optional `cancel_event: threading.Event`. On each stdout-loop iteration it checks `if cancel_event and cancel_event.is_set(): proc.terminate(); proc.wait(timeout=5); raise CancelledError`. This **actually terminates the orchestrator child process** so the ffmpeg/render subprocess does not keep running after a cancel. (Group E wires the dashboard's `c` action to set the item's `cancel_event` and also call `workers.cancel_group(self, "produce")`.)

**Files:**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/engine.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`

**Steps:**

- [ ] **Step 1: Write failing tests for stdout forwarding, ItemState input, non-zero exit, and cancellation killing the child.**
  Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`:
  ```python
  import threading

  import pytest
  from scripts.pipeline.state import ItemState


  class _FakeProc:
      """Stand-in for subprocess.Popen with a fixed stdout + exit code.
      Records whether terminate() was called so the cancel test can assert it."""
      def __init__(self, lines, code):
          self.stdout = iter(lines)
          self._code = code
          self.terminated = False

      def terminate(self):
          self.terminated = True

      def wait(self, timeout=None):
          return self._code


  def test_produce_forwards_stdout_and_returns_path(tmp_path, monkeypatch):
      monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)
      monkeypatch.setattr(engine, "_write_config",
                          lambda c, t, f, od, r: od / "cfg.yaml")
      monkeypatch.setattr(engine.subprocess, "Popen",
                          lambda *a, **k: _FakeProc(["line one\n", "line two\n"], 0))

      t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
      c = {"id": "abc", "title": "T", "format": "carousel", "warnings": []}
      stages = []
      out = engine.produce(c, t, "carousel",
                           lambda s, m, p=None: stages.append((s, m, p)))
      assert out == tmp_path / "abc"
      assert ("produce", "line one", None) in stages
      assert ("produce", "line two", None) in stages


  def test_produce_accepts_itemstate(tmp_path, monkeypatch):
      monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)
      monkeypatch.setattr(engine, "_write_config",
                          lambda c, t, f, od, r: od / "cfg.yaml")
      monkeypatch.setattr(engine.subprocess, "Popen",
                          lambda *a, **k: _FakeProc([], 0))
      t = _tmpl("diy-style", "video", "make_video.py")
      item = ItemState(candidate={"id": "vid1", "title": "T"},
                       format="video", template="diy-style")
      out = engine.produce(item, t, "video", print)
      assert out == tmp_path / "vid1"


  def test_produce_raises_on_nonzero_exit(tmp_path, monkeypatch):
      monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)
      monkeypatch.setattr(engine, "_write_config",
                          lambda c, t, f, od, r: od / "cfg.yaml")
      monkeypatch.setattr(engine.subprocess, "Popen",
                          lambda *a, **k: _FakeProc(["boom\n"], 2))
      t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
      c = {"id": "abc", "title": "T", "format": "carousel", "warnings": []}
      with pytest.raises(RuntimeError, match=r"make_carousel\.py exited 2"):
          engine.produce(c, t, "carousel", print)


  def test_produce_cancel_terminates_child(tmp_path, monkeypatch):
      monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)
      monkeypatch.setattr(engine, "_write_config",
                          lambda c, t, f, od, r: od / "cfg.yaml")
      proc = _FakeProc(["one\n", "two\n", "three\n"], 0)
      monkeypatch.setattr(engine.subprocess, "Popen", lambda *a, **k: proc)

      ev = threading.Event()
      ev.set()  # already cancelled before the first loop iteration
      t = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
      c = {"id": "abc", "title": "T", "format": "carousel", "warnings": []}
      with pytest.raises(engine.CancelledError):
          engine.produce(c, t, "carousel", print, cancel_event=ev)
      assert proc.terminated is True  # the orchestrator child was killed
  ```

- [ ] **Step 2: Run and watch FAIL.**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py -k "produce" -v
  ```
  Expected: `AttributeError: module 'scripts.pipeline.engine' has no attribute 'produce'` (FAIL).

- [ ] **Step 3: Implement `produce` with `cancel_event` support.**
  Append at the end of `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/pipeline/engine.py`:
  ```python
  def produce(item_or_candidate, template: Template, fmt: str,
              report: Report, cancel_event: threading.Event | None = None) -> Path:
      """Render. Accepts either an ItemState (reads .candidate) or a candidate
      dict. Writes a generated config YAML into output/autopilot/<id>/, builds the
      orchestrator command from `template`, runs it as a subprocess, forwards each
      stdout line via report("produce", line, None), and returns the output Path.

      cancel_event (DECISIONS D8 / spec §5.4): an optional threading.Event. On each
      stdout-loop iteration, if it is set, terminate the orchestrator child,
      wait up to 5s, and raise CancelledError — so the render subprocess does not
      keep running after a cancel.

      Non-zero exit -> RuntimeError(f"{orchestrator} exited {code}") so the batch
      worker flips the item to error. (spec §5.4)
      """
      candidate = getattr(item_or_candidate, "candidate", item_or_candidate)
      ratio = candidate.get("ratio") or (template.ratios[0] if template.ratios else None)
      out_dir = _item_output_dir(candidate)

      config_path = _write_config(candidate, template, fmt, out_dir, ratio)
      cmd = _build_command(template, config_path, out_dir, ratio)

      report("produce", f"running {template.orchestrator}…", None)
      proc = subprocess.Popen(
          cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
          text=True, bufsize=1, cwd=str(REPO_ROOT),
      )
      for line in proc.stdout:                 # line-buffered
          if cancel_event is not None and cancel_event.is_set():
              proc.terminate()
              try:
                  proc.wait(timeout=5)
              except Exception:  # noqa: BLE001 — best-effort kill
                  log.warning("orchestrator did not exit within 5s of terminate")
              raise CancelledError(f"{template.orchestrator} cancelled")
          report("produce", line.rstrip("\n"), None)
      code = proc.wait()
      if code != 0:
          raise RuntimeError(f"{template.orchestrator} exited {code}")

      candidate["output_dir"] = str(out_dir)
      report("done", "produced", 1.0)
      return out_dir
  ```

- [ ] **Step 4: Run the produce tests; watch them PASS.**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py -k "produce" -v
  ```
  Expected: `test_produce_forwards_stdout_and_returns_path PASSED`, `test_produce_accepts_itemstate PASSED`, `test_produce_raises_on_nonzero_exit PASSED`, `test_produce_cancel_terminates_child PASSED`.

- [ ] **Step 5: Run the full engine test file to confirm no regressions.**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py -v
  ```
  Expected: every test in the file PASSED.

- [ ] **Step 6: Commit.**
  ```bash
  git add scripts/pipeline/engine.py tests/test_engine_headless.py && git commit -m "engine: produce() — subprocess run, stdout forwarding, cancel kills child (D8), raise on non-zero exit"
  ```

---

### Task D.8: End-to-end headless batch test — stage order, error isolation, warning surfacing

The capstone integration test for §7's "engine end-to-end with `report=print` and Playwright/Claude/subprocess stubbed." It drives a small `for`-loop batch over multiple `ItemState`s — exactly the loop the headless `--no-tui` path and the TUI worker both run — and asserts: (1) stage order is `enrich…` then `produce/done`; (2) one item whose `produce` raises flips to `error` while the batch **continues**; (3) a video-download failure becomes a `warning`, not an error.

**Files:**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`

**Steps:**

- [ ] **Step 1: Write the failing end-to-end batch test.**
  Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_engine_headless.py`:
  ```python
  def _run_batch(items, templates_by_name, report):
      """Mirror the headless --no-tui / TUI worker loop: sequential, cap 1.
      A raised stage flips ONE item to error; the batch continues. This is the
      exact contract under test — no production code imports this helper.
      """
      import time as _time
      for it in items:
          try:
              it.stage = "enrich"
              it.last_update = _time.monotonic()
              engine.enrich(it.candidate, it.format, report)
              it.warnings = list(it.candidate.get("warnings", []))
              it.stage = "produce"
              it.last_update = _time.monotonic()
              tmpl = templates_by_name[it.template]
              out = engine.produce(it, tmpl, it.format, report)
              it.output_dir = str(out)
              it.stage = "done"
          except Exception as e:  # noqa: BLE001 — error isolation per spec §5.4
              report("error", str(e), None)
              it.stage = "error"


  def test_batch_stage_order_error_isolation_and_warning(tmp_path, monkeypatch):
      monkeypatch.setattr(engine, "AUTOPILOT_OUT", tmp_path)

      # --- stub all externals ---
      def fake_fetch(url):
          # item "bad" carries a (failing) video so we exercise the warning path
          is_video = "bad" in (url or "")
          return {
              "title": "T", "selftext": "body", "subreddit": "LocalLLaMA",
              "permalink": "/r/x/comments/abc/hi/",
              "is_video": is_video, "is_gallery": False,
              "media_url": "" if is_video else "https://i.redd.it/x.jpg",
              "gallery_urls": [], "_screenshot_bytes": b"PNG",
          }

      monkeypatch.setattr(engine, "fetch_post_playwright", fake_fetch)
      monkeypatch.setattr(engine, "download_file",
                          lambda u, d: (d.parent.mkdir(parents=True, exist_ok=True),
                                        d.write_bytes(b"i"), d)[-1])
      monkeypatch.setattr(engine, "download_video_ytdlp", lambda u, dd: None)  # always fails
      monkeypatch.setattr(engine, "draft_from_topic",
                          lambda topic, text=None: {"hook": "H", "headline": "HL",
                                                    "body_bullets": ["a", "b"]})

      # subprocess: ok for "good"/"bad" items, exit 2 for the "fail" item
      def fake_popen(cmd, **kw):
          fail = any("failcfg" in str(a) for a in cmd)
          return _FakeProc(["render line\n"], 2 if fail else 0)

      monkeypatch.setattr(engine.subprocess, "Popen", fake_popen)

      # force the failing item's config path to contain "failcfg"
      orig_write = engine._write_config

      def patched_write(c, t, f, od, r):
          p = orig_write(c, t, f, od, r)
          if c["id"] == "fail":
              target = od / "failcfg.yaml"
              target.write_text(p.read_text(), encoding="utf-8")
              return target
          return p

      monkeypatch.setattr(engine, "_write_config", patched_write)

      cover = _tmpl("carousel-cover", "carousel", "make_carousel.py", "cover")
      templates = {"carousel-cover": cover}

      good = ItemState(candidate={"id": "good", "url": "https://r/good",
                                  "title": "T", "body": "b", "warnings": []},
                       format="carousel", template="carousel-cover")
      warn = ItemState(candidate={"id": "bad", "url": "https://r/bad",
                                  "title": "T", "body": "b", "warnings": []},
                       format="carousel", template="carousel-cover")
      fail = ItemState(candidate={"id": "fail", "url": "https://r/fail",
                                  "title": "T", "body": "b", "warnings": []},
                       format="carousel", template="carousel-cover")

      stages = []
      _run_batch([good, warn, fail], templates,
                 lambda s, m, p=None: stages.append((s, m, p)))

      # (1) stage order: enrich steps precede produce, for the first item
      stage_tokens = [s for (s, _m, _p) in stages]
      first_enrich = stage_tokens.index("enrich")
      first_produce = stage_tokens.index("produce")
      assert first_enrich < first_produce

      # (2) error isolation: fail flips to error, batch still finished good + warn
      assert good.stage == "done"
      assert warn.stage == "done"
      assert fail.stage == "error"
      assert ("error", "make_carousel.py exited 2", None) in stages

      # (3) video-download failure became a warning, not an error
      assert warn.warnings == ["video couldn't download — used screenshot"]
      assert good.warnings == []
  ```

- [ ] **Step 2: Run and watch FAIL (confirm it fails on a concrete assertion, not an import error).**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py::test_batch_stage_order_error_isolation_and_warning -v
  ```
  Expected: this is the integration of already-implemented pieces; if any wiring is off it FAILs on a concrete assertion (e.g. `assert warn.warnings == [...]`). Read the failure and fix the offending engine code, not the test, until it is green.

- [ ] **Step 3: No new production code is required** — this test composes the already-built `enrich` + `produce`. If it passes immediately, proceed. If it fails, the failure pinpoints a real wiring bug in an earlier task (e.g. `enrich` not copying `candidate["warnings"]` through, or `produce` not raising the exact message). Fix the root cause in `engine.py` and re-run.

- [ ] **Step 4: Run the full engine suite; watch everything PASS.**
  ```bash
  .venv/bin/python -m pytest tests/test_engine_headless.py -v
  ```
  Expected: all tests in `tests/test_engine_headless.py` PASSED, including the end-to-end batch test.

- [ ] **Step 5: Commit.**
  ```bash
  git add tests/test_engine_headless.py scripts/pipeline/engine.py && git commit -m "engine: end-to-end headless batch test — stage order, error isolation, warning surfacing"
  ```

---


## Group E — Textual TUI


This group builds the only part of the system that imports `textual`: `scripts/tui/`. Everything imports via the **repo-root + `scripts.` prefix** scheme (D1).

**Preconditions (owned by other groups — do NOT create these here):**
- **Group A test harness (D2):** `tests/__init__.py`, `tests/conftest.py` (puts the repo root on `sys.path`), and repo-root `pytest.ini` (`asyncio_mode = auto`, `testpaths = tests`) already exist. Group E never creates or overwrites them, and never creates a repo-root `./conftest.py`.
- **Group A deps (D3):** `textual>=8.2.7`, `pytest>=9.0.3`, `pytest-asyncio>=1.4.0` are already in `.venv` and already pinned in `requirements.txt`. Group E never edits `requirements.txt`.
- **Group A package markers (D1):** `scripts/__init__.py`, `scripts/pipeline/__init__.py` (exports the `Report` alias) already exist. Group E creates only `scripts/tui/__init__.py` and `scripts/tui/screens/__init__.py`.
- **Groups B/C/D engine contracts:** `scripts/pipeline/state.py` (`ItemState`, `STAGES`, `stall_badge`), `scripts/pipeline/registry.py` (`Template`, `TemplateFits`, `TemplateInputs`, `load_templates`), `scripts/pipeline/ranking.py` (`hard_filter`, `rank_templates`), `scripts/pipeline/engine.py` (`discover`/`enrich`/`produce`, `TEMPLATES_DIR`, module-level `class CancelledError(Exception)`).
- **Group D produce() cancellation seam (D8):** `engine.produce(item, template, fmt, report, cancel_event=None)` accepts an optional `threading.Event`; it `proc.terminate()`s the orchestrator subprocess and raises `engine.CancelledError` when the event is set. Group E wires the dashboard's `c` action to set that event (Task E.7) — Group E does NOT implement produce()'s subprocess kill.
- **Group A backfill (D7):** the 8 `renderer/templates/*/template.yaml` sidecars exist. The Pilot smoke test (Task E.10) ranks the real registry, so those 8 sidecars MUST be present.
- **Group F owns `scripts/autopilot.py` (D4):** Group E does NOT write or rewrite `scripts/autopilot.py`. Group F calls `AutopilotApp(initial_args=args).run()` against the constructor Group E defines in Task E.4.

**Textual is pinned to 8.2.7 (D3/D11).** The verified API facts to use (do not guess): `from textual.worker_manager import WorkerManager` with `cancel_group(self, node, group)` (call `self.app.workers.cancel_group(self, "produce")` from a screen); `@work(thread=True)` for blocking workers + `self.call_from_thread(fn, *args)`; `App.set_interval`/`Screen.set_interval`; `RadioSet.pressed_button` exists and a `RadioButton.label` is a Rich `Text` (use `.plain`); `OptionList` for the ranked picker; `ProgressBar` for per-row progress; `Static` docked bottom for the persistent footer.

All commands run from the repo root `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel`. The Python interpreter is always `.venv/bin/python`.

---

### Task E.1: Scaffold the `tui` package + verify the pinned Textual API surface

This task creates ONLY the two `tui` package markers and proves every Textual symbol the screens use exists on the pinned 8.2.7. It does NOT touch `requirements.txt`, `tests/`, `conftest.py`, `pytest.ini`, `scripts/__init__.py`, or `scripts/pipeline/__init__.py` (Group A owns all of those — see Preconditions).

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/__init__.py`
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/screens/__init__.py`

Steps:

- [ ] **Step 1: Confirm the pinned deps are present (no-op precondition; does NOT edit requirements.txt).** Group A already installed and pinned these (D3); run only to confirm.
  ```bash
  uv pip install --python .venv/bin/python "textual>=8.2.7" "pytest>=9.0.3" "pytest-asyncio>=1.4.0"
  ```

- [ ] **Step 2: Probe the installed Textual API and record the version.** This proves every symbol the screens use actually exists on 8.2.7 before writing them — including the version-sensitive accessors the critic flagged (`WorkerManager.cancel_group`, `RadioSet.pressed_button`, `RadioButton.label.plain`).
  ```bash
  .venv/bin/python - <<'PY'
  import inspect
  import textual
  print("textual", textual.__version__)
  from textual.app import App, ComposeResult           # noqa
  from textual.screen import Screen                     # noqa
  from textual.worker import Worker, WorkerState        # noqa
  from textual.worker_manager import WorkerManager      # noqa
  from textual import work                              # noqa
  from textual.widgets import (                          # noqa
      Header, Footer, Static, Button, Checkbox, Input, DataTable,
      SelectionList, OptionList, RadioSet, RadioButton,
      ProgressBar, Log, Label,
  )
  from textual.widgets.selection_list import Selection  # noqa
  from textual.widgets.option_list import Option        # noqa
  # Version-sensitive accessors the critic flagged:
  sig = inspect.signature(WorkerManager.cancel_group)
  assert list(sig.parameters)[:3] == ["self", "node", "group"], sig
  assert hasattr(RadioSet, "pressed_button"), "RadioSet.pressed_button missing"
  rb = RadioButton("carousel")
  assert hasattr(rb.label, "plain"), "RadioButton.label has no .plain"
  assert rb.label.plain == "carousel", rb.label.plain
  print("cancel_group sig:", sig)
  print("API probe OK")
  PY
  ```
  Expected: prints `textual 8.2.7`, `cancel_group sig: (self, node: 'DOMNode', group: 'str') -> 'list[Worker]'`, then `API probe OK`. If any assertion fails, READ the Textual 8.2.7 docs (`https://textual.textualize.io/`) for the correct accessor before writing the screens — do not proceed with a symbol the probe rejected.

- [ ] **Step 3: Create the two `tui` package markers.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/__init__.py`:
  ```python
  """Textual TUI for autopilot. The only package that imports `textual`."""
  ```
  Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/screens/__init__.py`:
  ```python
  """Autopilot TUI screens (one module per linear screen)."""
  ```

- [ ] **Step 4: Verify the package imports cleanly with the repo-root + `scripts.` scheme (D1).**
  ```bash
  .venv/bin/python -c "import scripts.tui, scripts.tui.screens; print('tui package OK')"
  ```
  Expected: `tui package OK`.

- [ ] **Step 5: Commit.**
  ```bash
  git add scripts/tui/__init__.py scripts/tui/screens/__init__.py
  git commit -m "tui: scaffold tui package + verify pinned textual 8.2.7 API surface"
  ```

---

### Task E.2: `RunState` — the shared TUI-side run model

A single object the app owns and screens read/write: the sources dict, the candidate pool, the queue of `ItemState`, and a one-time-cached template list (so screens never re-glob `renderer/templates/` per item). Keeping it separate from the engine keeps screens thin and unit-testable without a terminal.

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/run_state.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_run_state.py`

Steps:

- [ ] **Step 1: Write the failing test.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_run_state.py`:
  ```python
  from __future__ import annotations

  from scripts.pipeline.state import ItemState
  from scripts.tui.run_state import RunState


  def test_runstate_defaults_empty():
      rs = RunState()
      assert rs.sources == {"reddit_subs": [], "rss_feeds": False, "pasted_url": None}
      assert rs.candidates == []
      assert rs.queue == []
      assert rs.templates == []


  def test_queue_from_candidates_builds_itemstates():
      rs = RunState()
      c1 = {"id": "a", "title": "Post A", "url": "u1", "score": 9}
      c2 = {"id": "b", "title": "Post B", "url": "u2", "score": 4}
      rs.candidates = [c1, c2]
      rs.queue_from_candidates([0, 1])
      assert len(rs.queue) == 2
      assert all(isinstance(it, ItemState) for it in rs.queue)
      assert rs.queue[0].candidate is c1
      assert rs.queue[0].stage == "queued"


  def test_queue_from_candidates_ignores_out_of_range():
      rs = RunState()
      rs.candidates = [{"id": "a", "title": "A", "url": "u"}]
      rs.queue_from_candidates([0, 5, -1])
      assert len(rs.queue) == 1
  ```
  Run it (expected FAIL — module missing):
  ```bash
  .venv/bin/python -m pytest tests/test_run_state.py -v
  ```

- [ ] **Step 2: Implement `RunState`.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/run_state.py`:
  ```python
  """RunState — the TUI-owned model shared across screens.

  Holds the chosen sources, the discovered candidate pool, the queue of ItemState
  objects, and a one-time-cached registry of Template objects (loaded once at app
  startup so Screen 3 and the production worker never re-glob renderer/templates/
  per item). Pure data + a couple of helpers; imports no textual.
  """
  from __future__ import annotations

  from dataclasses import dataclass, field

  from scripts.pipeline.registry import Template
  from scripts.pipeline.state import ItemState


  def _default_sources() -> dict:
      return {"reddit_subs": [], "rss_feeds": False, "pasted_url": None}


  @dataclass
  class RunState:
      sources: dict = field(default_factory=_default_sources)
      candidates: list[dict] = field(default_factory=list)
      queue: list[ItemState] = field(default_factory=list)
      templates: list[Template] = field(default_factory=list)

      def queue_from_candidates(self, indices: list[int]) -> None:
          """Build the queue from selected candidate-pool indices (in order).

          Out-of-range indices are ignored. Each selected candidate becomes a
          fresh ItemState in stage 'queued'.
          """
          self.queue = [
              ItemState(candidate=self.candidates[i])
              for i in indices
              if 0 <= i < len(self.candidates)
          ]
  ```

- [ ] **Step 3: Run the test (expected PASS).**
  ```bash
  .venv/bin/python -m pytest tests/test_run_state.py -v
  ```
  Expected: 3 passed.

- [ ] **Step 4: Commit.**
  ```bash
  git add scripts/tui/run_state.py tests/test_run_state.py
  git commit -m "tui: add RunState shared run model (+ cached templates) + tests"
  ```

---

### Task E.3: `make_report` — the thread-safe `Report` factory that stamps `last_update`

The single engine↔UI contract. The engine calls `report(stage, message, pct)` from a worker thread; this factory binds it to one `ItemState`, updating `stage/message/pct` and stamping `last_update = time.monotonic()` — exactly the side effect the spec mandates (§5.2). Pure and unit-testable (no textual import).

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/reporting.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_reporting.py`

Steps:

- [ ] **Step 1: Write the failing test.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_reporting.py`:
  ```python
  from __future__ import annotations

  from scripts.pipeline.state import ItemState
  from scripts.tui.reporting import make_report


  def test_make_report_updates_item_fields():
      item = ItemState(candidate={"title": "x"})
      clock = iter([100.0, 101.0])
      report = make_report(item, clock=lambda: next(clock))

      report("enrich", "drafting copy…", 0.4)
      assert item.stage == "enrich"
      assert item.message == "drafting copy…"
      assert item.pct == 0.4
      assert item.last_update == 100.0

      report("produce", "ffmpeg line", None)
      assert item.stage == "produce"
      assert item.message == "ffmpeg line"
      assert item.pct is None
      assert item.last_update == 101.0


  def test_make_report_default_pct_is_none():
      item = ItemState(candidate={})
      report = make_report(item, clock=lambda: 5.0)
      report("rank", "scoring…")
      assert item.pct is None
      assert item.last_update == 5.0


  def test_make_report_returns_none():
      item = ItemState(candidate={})
      report = make_report(item, clock=lambda: 0.0)
      assert report("done", "ok", 1.0) is None
  ```
  Run it (expected FAIL):
  ```bash
  .venv/bin/python -m pytest tests/test_reporting.py -v
  ```

- [ ] **Step 2: Implement `make_report`.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/reporting.py`:
  ```python
  """make_report — bind a Report callback to a single ItemState.

  The engine calls report(stage, message, pct) on every stage start/step/finish.
  This factory's callback mutates the bound ItemState and stamps last_update with
  a monotonic timestamp — that timestamp is the sole stall-detection key (§5.3).
  The `clock` arg is injectable purely for deterministic tests.
  """
  from __future__ import annotations

  import time
  from typing import Callable, Optional

  from scripts.pipeline import Report
  from scripts.pipeline.state import ItemState


  def make_report(
      item: ItemState,
      clock: Callable[[], float] = time.monotonic,
  ) -> Report:
      def report(stage: str, message: str, pct: Optional[float] = None) -> None:
          item.stage = stage
          item.message = message
          item.pct = pct
          item.last_update = clock()

      return report
  ```

- [ ] **Step 3: Run the test (expected PASS).**
  ```bash
  .venv/bin/python -m pytest tests/test_reporting.py -v
  ```
  Expected: 3 passed.

- [ ] **Step 4: Commit.**
  ```bash
  git add scripts/tui/reporting.py tests/test_reporting.py
  git commit -m "tui: add make_report Report factory binding ItemState + monotonic stamp"
  ```

---

### Task E.4: The `AutopilotApp` shell + persistent footer + Screen 1 (Start / Sources)

Builds the `App`, registers screens, wires the persistent status footer (§4 / D10), loads the template registry ONCE into `RunState.templates`, and Screen 1 where the user toggles sources and presses START. START reads `sources.yaml` for default subreddits, populates `RunState.sources`, launches the discover worker, and pushes the candidates screen. The constructor is the canonical D5 form — `AutopilotApp(engine=None, initial_args=None)` — so Group F can call `AutopilotApp(initial_args=args).run()` and the Pilot smoke test can call `AutopilotApp(engine=stub)`.

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/footer.py`
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/app.py`
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/screens/start.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_tui_start.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_tui_footer.py`

Steps:

- [ ] **Step 1: Write the failing tests for the pure Screen-1 + footer helpers.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_tui_start.py`:
  ```python
  from __future__ import annotations

  from scripts.tui.screens.start import assemble_sources


  def test_assemble_sources_reddit_only():
      out = assemble_sources(
          reddit_subs=["r/LocalLLaMA", "r/singularity"],
          rss_enabled=False,
          pasted_url="",
      )
      assert out == {
          "reddit_subs": ["r/LocalLLaMA", "r/singularity"],
          "rss_feeds": False,
          "pasted_url": None,
      }


  def test_assemble_sources_url_trimmed_and_rss_on():
      out = assemble_sources(
          reddit_subs=[],
          rss_enabled=True,
          pasted_url="  https://x.com/a/b  ",
      )
      assert out == {
          "reddit_subs": [],
          "rss_feeds": True,
          "pasted_url": "https://x.com/a/b",
      }


  def test_assemble_sources_blank_url_is_none():
      out = assemble_sources(reddit_subs=[], rss_enabled=False, pasted_url="   ")
      assert out["pasted_url"] is None
  ```
  Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_tui_footer.py`:
  ```python
  from __future__ import annotations

  from scripts.pipeline.state import ItemState
  from scripts.tui.footer import footer_text


  def test_footer_text_no_active_item():
      assert footer_text(None, now=100.0) == "— idle"


  def test_footer_text_active_normal_shows_glyph_and_detail():
      item = ItemState(candidate={}, stage="enrich", message="drafting…", last_update=98.0)
      # idle 2s -> normal -> "▶ · drafting… · ⏱ 2s"
      out = footer_text(item, now=100.0)
      assert out.startswith("▶")
      assert "drafting…" in out
      assert "2s" in out


  def test_footer_text_active_stalled_shows_warn():
      item = ItemState(candidate={}, stage="produce", message="x", last_update=50.0)
      out = footer_text(item, now=100.0)  # idle 50s
      assert "▶" in out
      assert "50s" in out


  def test_footer_text_done_item_glyph():
      item = ItemState(candidate={}, stage="done", message="done", last_update=99.0)
      out = footer_text(item, now=100.0)
      assert out.startswith("✓")
  ```
  Run them (expected FAIL):
  ```bash
  .venv/bin/python -m pytest tests/test_tui_start.py tests/test_tui_footer.py -v
  ```

- [ ] **Step 2: Implement the persistent footer (§4 / D10).** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/footer.py`:
  ```python
  """StatusFooter — the persistent app-level footer (§4).

  A single Static docked at the bottom of every screen showing
  `stage glyph · detail · ⏱ idle-seconds` for the currently active item. It is
  mounted ONCE on the App and refreshed by the App's 1s set_interval tick (D10),
  not per-screen. `footer_text` is the pure renderer (unit-tested without a UI).
  """
  from __future__ import annotations

  from textual.widgets import Static

  from scripts.pipeline.state import ItemState

  _GLYPHS = {
      "queued": "—",
      "rank": "▶",
      "enrich": "▶",
      "produce": "▶",
      "done": "✓",
      "error": "✗",
      "cancelled": "⊘",
  }


  def footer_text(item: ItemState | None, now: float) -> str:
      """Render the persistent footer line (pure). `now` is monotonic seconds."""
      if item is None:
          return "— idle"
      glyph = _GLYPHS.get(item.stage, "—")
      idle = int(now - item.last_update)
      detail = item.message or item.stage
      return f"{glyph} · {detail} · ⏱ {idle}s"


  class StatusFooter(Static):
      """Docked-bottom status line. The App's tick calls update_status()."""

      def update_status(self, item: ItemState | None, now: float) -> None:
          self.update(footer_text(item, now))
  ```

- [ ] **Step 3: Implement Screen 1.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/screens/start.py`:
  ```python
  """Screen 1 — Start / Sources.

  Toggle Reddit subs, RSS, and a pasted URL; press START to launch discovery.
  `assemble_sources` is the pure helper (unit-tested without a terminal).
  """
  from __future__ import annotations

  from pathlib import Path

  import yaml
  from textual.app import ComposeResult
  from textual.containers import Vertical
  from textual.screen import Screen
  from textual.widgets import Button, Checkbox, Footer, Header, Input, Label, SelectionList
  from textual.widgets.selection_list import Selection

  REPO_ROOT = Path(__file__).resolve().parents[3]  # .../ai-news-shorts-channel


  def assemble_sources(
      reddit_subs: list[str],
      rss_enabled: bool,
      pasted_url: str,
  ) -> dict:
      """Build the engine `sources` dict (Screen-1 contract).

      Returns {"reddit_subs": [...], "rss_feeds": bool, "pasted_url": str|None}.
      A blank/whitespace URL becomes None.
      """
      url = (pasted_url or "").strip()
      return {
          "reddit_subs": list(reddit_subs),
          "rss_feeds": bool(rss_enabled),
          "pasted_url": url or None,
      }


  def default_subreddits() -> list[str]:
      """Read subreddit handles from sources.yaml; fall back to a small default set.

      Accepts either a top-level `subreddits:` list or a `reddit:` mapping; any
      read/parse failure degrades to the default list (never raises).
      """
      path = REPO_ROOT / "sources.yaml"
      fallback = ["r/LocalLLaMA", "r/MachineLearning", "r/singularity"]
      try:
          data = yaml.safe_load(path.read_text(encoding="utf-8"))
      except (OSError, yaml.YAMLError):
          return fallback
      if not isinstance(data, dict):
          return fallback
      subs = data.get("subreddits")
      if not isinstance(subs, list):
          reddit = data.get("reddit")
          subs = reddit.get("subreddits") if isinstance(reddit, dict) else None
      if not isinstance(subs, list) or not subs:
          return fallback
      out: list[str] = []
      for s in subs:
          s = str(s).strip()
          if not s:
              continue
          out.append(s if s.startswith("r/") else f"r/{s}")
      return out or fallback


  class StartScreen(Screen):
      BINDINGS = [("enter", "start", "Start")]

      def compose(self) -> ComposeResult:
          yield Header(show_clock=False)
          subs = default_subreddits()
          with Vertical(id="start-body"):
              yield Label("Sources", id="start-title")
              yield Label("Reddit subreddits (space to toggle):")
              yield SelectionList[str](
                  *[Selection(s, s, True) for s in subs],
                  id="sub-list",
              )
              yield Checkbox("Include RSS (latest data/raw/*.jsonl)", value=False, id="rss-toggle")
              yield Input(placeholder="Paste a URL (optional)", id="url-input")
              yield Button("▶ START", variant="success", id="start-btn")
          yield Footer()

      def action_start(self) -> None:
          self._start()

      def on_button_pressed(self, event: Button.Pressed) -> None:
          if event.button.id == "start-btn":
              self._start()

      def _start(self) -> None:
          sub_list = self.query_one("#sub-list", SelectionList)
          rss = self.query_one("#rss-toggle", Checkbox)
          url = self.query_one("#url-input", Input)
          sources = assemble_sources(
              reddit_subs=list(sub_list.selected),
              rss_enabled=bool(rss.value),
              pasted_url=url.value,
          )
          # Delegate to the app: store sources, run discovery worker, advance.
          self.app.begin_discovery(sources)
  ```

- [ ] **Step 4: Implement the App shell.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/app.py`:
  ```python
  """AutopilotApp — Textual application shell.

  Owns the RunState, mounts the persistent status footer (§4), loads the template
  registry once, wires background workers for the heavy engine stages, runs a 1s
  tick (stall detection + footer refresh), and routes between the five linear
  screens. The `engine` attr is injectable (default = the real pipeline.engine)
  so Pilot smoke tests can stub it; `initial_args` is the argparse.Namespace that
  Group F's autopilot.py passes (or None). (D5)
  """
  from __future__ import annotations

  import threading
  import time
  from pathlib import Path

  from textual.app import App, ComposeResult

  from scripts.pipeline import engine as _real_engine
  from scripts.pipeline.registry import load_templates
  from scripts.tui.footer import StatusFooter
  from scripts.tui.reporting import make_report
  from scripts.tui.run_state import RunState
  from scripts.tui.screens.candidates import CandidatesScreen
  from scripts.tui.screens.dashboard import DashboardScreen
  from scripts.tui.screens.results import ResultsScreen
  from scripts.tui.screens.setup import SetupScreen
  from scripts.tui.screens.start import StartScreen

  # Active stages used for the persistent footer's "current item" lookup.
  _ACTIVE_STAGES = ("rank", "enrich", "produce")


  class AutopilotApp(App):
      CSS = """
      Screen { align: center top; }
      #start-body, #setup-body { padding: 1 2; }
      #start-title, #setup-title, #results-title { text-style: bold; }
      StatusFooter { dock: bottom; height: 1; background: $panel; color: $text; }
      .stalled { color: red; }
      .working { color: yellow; }
      """
      TITLE = "Autopilot"

      def __init__(self, engine=None, initial_args=None) -> None:
          super().__init__()
          # engine: the pipeline.engine module (or a stub in tests); default = real.
          self.engine = engine if engine is not None else _real_engine
          # initial_args: argparse.Namespace from autopilot.py (Group F), or None.
          self.initial_args = initial_args
          self.run_state = RunState()
          self._setup_index = 0          # which queue item Screen 3 is configuring
          self._cancel_events: dict[int, threading.Event] = {}  # queue index -> Event (D8)

      def compose(self) -> ComposeResult:
          # The persistent footer is mounted on the App so it spans all screens (§4).
          yield StatusFooter("— idle", id="status-footer")

      def on_mount(self) -> None:
          # Load the template registry ONCE (cached on RunState) so screens never
          # re-glob renderer/templates/ per item.
          try:
              self.run_state.templates = load_templates(Path(self.engine.TEMPLATES_DIR))
          except Exception:  # noqa: BLE001 — never let a registry hiccup block boot
              self.run_state.templates = []
          # One tick: stall detection on the dashboard + persistent footer refresh.
          self.set_interval(1.0, self._app_tick)
          self.push_screen(StartScreen())

      # ---- persistent footer + stall tick (§4 / §5.3 / D10) ----------------
      def _active_item(self):
          for item in self.run_state.queue:
              if item.stage in _ACTIVE_STAGES:
                  return item
          return None

      def _app_tick(self) -> None:
          now = time.monotonic()
          footer = self.query_one("#status-footer", StatusFooter)
          footer.update_status(self._active_item(), now)
          # Let the dashboard refresh its own rows on the same beat.
          scr = self.screen
          if isinstance(scr, DashboardScreen):
              scr.refresh_rows(now)

      # ---- Screen 1 -> discovery ------------------------------------------
      def begin_discovery(self, sources: dict) -> None:
          self.run_state.sources = sources
          self.push_screen(CandidatesScreen())
          self._discover_worker(sources)

      def _discover_worker(self, sources: dict):
          from textual import work

          @work(thread=True, exclusive=True, group="discover")
          def _run(self=self, sources=sources):
              report = self._discovery_report()
              candidates = self.engine.discover(sources, report)
              self.call_from_thread(self._on_candidates, candidates)

          return _run()

      def _discovery_report(self):
          # Discovery has no single active item; forward to the candidates screen.
          def report(stage: str, message: str, pct=None) -> None:
              self.call_from_thread(self._discovery_status, message)

          return report

      def _discovery_status(self, message: str) -> None:
          scr = self.screen
          if isinstance(scr, CandidatesScreen):
              scr.set_status(message)

      def _on_candidates(self, candidates: list[dict]) -> None:
          self.run_state.candidates = candidates
          if isinstance(self.screen, CandidatesScreen):
              self.screen.load_candidates(candidates)

      # ---- Screen 2 -> queue + Screen 3 -----------------------------------
      def queue_and_setup(self, indices: list[int]) -> None:
          self.run_state.queue_from_candidates(indices)
          self._setup_index = 0
          self._cancel_events = {}
          self._advance_setup()

      def _advance_setup(self) -> None:
          if self._setup_index >= len(self.run_state.queue):
              self._begin_batch()
              return
          item = self.run_state.queue[self._setup_index]
          self.push_screen(SetupScreen(item, self._setup_index))

      def setup_confirmed(self, fmt: str, ratio: str, template_name: str, total_slides: int | None) -> None:
          item = self.run_state.queue[self._setup_index]
          item.format = fmt
          item.template = template_name
          # ratio + slide count travel on the candidate dict for produce()'s config.
          # Canonical key is "ratio" (NO underscore): engine.produce() reads
          # candidate.get("ratio"), so storing it under this exact key is what makes
          # the Screen-3 ratio choice actually reach the renderer (fixes the
          # "ratio silently dropped" handoff bug). "_total_slides" is consumed by
          # engine._write_config()'s carousel branch (Group D, Task D.6).
          item.candidate["ratio"] = ratio
          if total_slides is not None:
              item.candidate["_total_slides"] = total_slides
          self._setup_index += 1
          self.pop_screen()  # drop the SetupScreen we just confirmed
          self._advance_setup()

      def setup_skipped(self) -> None:
          item = self.run_state.queue[self._setup_index]
          item.stage = "cancelled"
          self._setup_index += 1
          self.pop_screen()
          self._advance_setup()

      # ---- Screen 4 -> sequential production ------------------------------
      def _begin_batch(self) -> None:
          self.push_screen(DashboardScreen())
          self._produce_worker()

      def _produce_worker(self):
          from textual import work

          @work(thread=True, exclusive=True, group="produce")
          def _run(self=self):
              for idx, item in enumerate(self.run_state.queue):
                  if item.stage == "cancelled" or item.template is None:
                      continue
                  cancel_event = threading.Event()
                  self._cancel_events[idx] = cancel_event
                  report = make_report(item)
                  try:
                      self.engine.enrich(item.candidate, item.format, report)
                      template = self._resolve_template(item.template)
                      # ratio lives on item.candidate["ratio"] (set in
                      # setup_confirmed); produce() reads it from the candidate.
                      out = self.engine.produce(
                          item, template, item.format, report,
                          cancel_event=cancel_event,
                      )
                      item.output_dir = str(out)
                      report("done", "done", 1.0)
                  except self.engine.CancelledError:
                      # Cancellation already flipped the item to 'cancelled' (D8).
                      if item.stage != "cancelled":
                          item.stage = "cancelled"
                      item.warnings.append("cancelled by user")
                  except Exception as exc:  # noqa: BLE001 — one bad item never kills the run
                      report("error", str(exc))
                      item.stage = "error"
              self.call_from_thread(self._on_batch_done)

          return _run()

      def _resolve_template(self, name: str):
          # Use the registry cached once at startup (no per-item re-glob).
          for t in self.run_state.templates:
              if t.name == name:
                  return t
          raise RuntimeError(f"template not found: {name}")

      def request_cancel(self, queue_index: int) -> None:
          """Dashboard 'c' action: set the active item's cancel Event so produce()
          terminates its orchestrator subprocess, and cancel the worker group (D8)."""
          event = self._cancel_events.get(queue_index)
          if event is not None:
              event.set()
          self.workers.cancel_group(self, "produce")

      def _on_batch_done(self) -> None:
          self.push_screen(ResultsScreen())
  ```

- [ ] **Step 5: Run the Screen-1 + footer unit tests (expected PASS).** These tests exercise only the pure helpers; importing `start.py`/`footer.py` pulls textual (installed) but not the other screens.
  ```bash
  .venv/bin/python -m pytest tests/test_tui_start.py tests/test_tui_footer.py -v
  ```
  Expected: 3 passed in test_tui_start.py + 4 passed in test_tui_footer.py = 7 passed. (`app.py` imports the other screen modules; if it is collected indirectly and fails because Tasks E.5–E.8 have not landed yet, run only these two files with the exact paths above.)

- [ ] **Step 6: Commit.**
  ```bash
  git add scripts/tui/app.py scripts/tui/footer.py scripts/tui/screens/start.py tests/test_tui_start.py tests/test_tui_footer.py
  git commit -m "tui: add AutopilotApp shell (D5 ctor) + persistent footer + Screen 1"
  ```

---

### Task E.5: Screen 2 — Candidate pool (multi-select, engagement-sorted)

A `DataTable` of the deduped, engagement-sorted pool. Columns: sel · score · type · source · title. `space` toggles a row, `a` selects all, `enter` queues the selection and moves to per-item setup.

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/screens/candidates.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_tui_candidates.py`

Steps:

- [ ] **Step 1: Write the failing test for the pure row-formatter.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_tui_candidates.py`:
  ```python
  from __future__ import annotations

  from scripts.tui.screens.candidates import candidate_row


  def test_candidate_row_full():
      c = {
          "score": 1234,
          "media_type": "video",
          "source_handle": "r/LocalLLaMA",
          "title": "A new open model drops",
      }
      sel, score, mtype, source, title = candidate_row(c, selected=True)
      assert sel == "[x]"
      assert score == "1234"
      assert mtype == "video"
      assert source == "r/LocalLLaMA"
      assert title == "A new open model drops"


  def test_candidate_row_defaults_and_unselected():
      sel, score, mtype, source, title = candidate_row({}, selected=False)
      assert sel == "[ ]"
      assert score == "0"
      assert mtype == "none"
      assert source == ""
      assert title == "(untitled)"


  def test_candidate_row_truncates_long_title():
      c = {"title": "x" * 100}
      _sel, _score, _mtype, _source, title = candidate_row(c, selected=False)
      assert len(title) <= 60
      assert title.endswith("…")
  ```
  Run it (expected FAIL):
  ```bash
  .venv/bin/python -m pytest tests/test_tui_candidates.py -v
  ```

- [ ] **Step 2: Implement Screen 2.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/screens/candidates.py`:
  ```python
  """Screen 2 — Candidate pool. Multi-select the deduped, engagement-sorted pool."""
  from __future__ import annotations

  from textual.app import ComposeResult
  from textual.screen import Screen
  from textual.widgets import DataTable, Footer, Header, Label


  def candidate_row(c: dict, selected: bool) -> tuple[str, str, str, str, str]:
      """Format one candidate dict into the 5 display cells (pure)."""
      sel = "[x]" if selected else "[ ]"
      score = str(int(c.get("score") or 0))
      mtype = c.get("media_type") or "none"
      source = c.get("source_handle") or ""
      title = c.get("title") or "(untitled)"
      if len(title) > 60:
          title = title[:59] + "…"
      return (sel, score, mtype, source, title)


  class CandidatesScreen(Screen):
      BINDINGS = [
          ("space", "toggle", "Toggle"),
          ("a", "select_all", "All"),
          ("enter", "queue", "Queue selection"),
      ]

      def __init__(self) -> None:
          super().__init__()
          self._selected: set[int] = set()
          self._row_keys: list = []  # DataTable row keys, index-aligned to candidates

      def compose(self) -> ComposeResult:
          yield Header(show_clock=False)
          yield Label("Scanning sources…", id="cand-status")
          table = DataTable(id="cand-table", cursor_type="row")
          table.add_columns("sel", "score", "type", "source", "title")
          yield table
          yield Footer()

      def set_status(self, message: str) -> None:
          self.query_one("#cand-status", Label).update(message)

      def load_candidates(self, candidates: list[dict]) -> None:
          table = self.query_one("#cand-table", DataTable)
          table.clear()
          self._row_keys = []
          self._selected = set()
          for i, c in enumerate(candidates):
              key = table.add_row(*candidate_row(c, selected=False))
              self._row_keys.append(key)
          self.set_status(f"{len(candidates)} candidates — space to select, enter to queue")

      def _refresh_row(self, idx: int) -> None:
          table = self.query_one("#cand-table", DataTable)
          c = self.app.run_state.candidates[idx]
          cells = candidate_row(c, selected=idx in self._selected)
          key = self._row_keys[idx]
          for col, value in zip(table.columns, cells):
              table.update_cell(key, col, value)

      def _cursor_index(self) -> int | None:
          table = self.query_one("#cand-table", DataTable)
          row = table.cursor_row
          if row is None or row < 0 or row >= len(self._row_keys):
              return None
          return row

      def action_toggle(self) -> None:
          idx = self._cursor_index()
          if idx is None:
              return
          if idx in self._selected:
              self._selected.discard(idx)
          else:
              self._selected.add(idx)
          self._refresh_row(idx)

      def action_select_all(self) -> None:
          self._selected = set(range(len(self._row_keys)))
          for idx in range(len(self._row_keys)):
              self._refresh_row(idx)

      def action_queue(self) -> None:
          indices = sorted(self._selected) or (
              [self._cursor_index()] if self._cursor_index() is not None else []
          )
          if not indices:
              self.set_status("select at least one post (space), then enter")
              return
          self.app.queue_and_setup(indices)
  ```

- [ ] **Step 3: Run the test (expected PASS).**
  ```bash
  .venv/bin/python -m pytest tests/test_tui_candidates.py -v
  ```
  Expected: 3 passed.

- [ ] **Step 4: Commit.**
  ```bash
  git add scripts/tui/screens/candidates.py tests/test_tui_candidates.py
  git commit -m "tui: add Screen 2 candidate pool (multi-select, engagement-sorted)"
  ```

---

### Task E.6: Screen 3 — Per-item setup (format + ratio + slide-count form, AI-ranked picker, `?` reason)

Per queued item: pick format (carousel/video), ratio, and — for carousels — a slide count; then see the AI-ranked eligible templates (top pre-selected) with rejected templates shown greyed with their reason (`hard_filter`). **Ratio + format are fixed BEFORE `hard_filter`/`rank_templates` run for that item (D10 §3.2)**, so hard_filter sees the exact `fmt`/`ratio` that `produce()` will use. Ranking runs in a worker with its OWN report sink (the critic's major fix — no reuse of `_discovery_report`). `enter` confirms; `s` skips; `?` shows the highlighted rejected template's filter reason. The picker only lists eligible options, so an override can never select a rejected template.

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/screens/setup.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_tui_setup.py`

Steps:

- [ ] **Step 1: Write the failing test for the pure option-label builders.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_tui_setup.py`:
  ```python
  from __future__ import annotations

  from scripts.tui.screens.setup import ranked_label, rejected_label


  def test_ranked_label_formats_score_and_reason():
      r = {"template": "carousel-cover", "score": 4.0, "reason": "punchy headline"}
      assert ranked_label(r) == "carousel-cover  (4.0)  — punchy headline"


  def test_ranked_label_missing_reason():
      r = {"template": "diy-style", "score": 5.0}
      assert ranked_label(r) == "diy-style  (5.0)"


  def test_rejected_label_greys_with_reason():
      assert rejected_label("news-reel", "needs video, you chose carousel") == (
          "✗ news-reel — needs video, you chose carousel"
      )
  ```
  Run it (expected FAIL):
  ```bash
  .venv/bin/python -m pytest tests/test_tui_setup.py -v
  ```

- [ ] **Step 2: Implement Screen 3.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/screens/setup.py`:
  ```python
  """Screen 3 — Per-item setup: format + ratio + slide-count form, AI-ranked picker.

  Loops once per queued item. Format + ratio are fixed BEFORE hard_filter/rank run
  (§3.2 / D10), so hard_filter sees the same fmt/ratio produce() will use. Rejected
  templates are shown greyed with reason; `?` shows the highlighted reject's reason.
  Soft-rank runs in a worker with its OWN report sink (updates #rank-status via
  call_from_thread). The OptionList only offers eligible templates, so an override
  can never select a failing template.
  """
  from __future__ import annotations

  from textual.app import ComposeResult
  from textual.containers import Horizontal, Vertical
  from textual.screen import Screen
  from textual.widgets import (
      Footer,
      Header,
      Input,
      Label,
      OptionList,
      RadioButton,
      RadioSet,
  )
  from textual.widgets.option_list import Option

  from scripts.pipeline.ranking import hard_filter, rank_templates
  from scripts.pipeline.state import ItemState


  def ranked_label(r: dict) -> str:
      """Label for an eligible, ranked template option (pure)."""
      base = f"{r['template']}  ({float(r['score']):.1f})"
      reason = r.get("reason")
      return f"{base}  — {reason}" if reason else base


  def rejected_label(template_name: str, reason: str) -> str:
      """Greyed label for a hard-filtered (rejected) template (pure)."""
      return f"✗ {template_name} — {reason}"


  class SetupScreen(Screen):
      BINDINGS = [
          ("enter", "confirm", "Confirm"),
          ("s", "skip", "Skip item"),
          ("question_mark", "explain", "Why greyed?"),
      ]

      def __init__(self, item: ItemState, index: int) -> None:
          super().__init__()
          self.item = item
          self.index = index
          self._rankings: list[dict] = []
          self._rejected: list[tuple] = []  # [(Template, reason), ...]

      def compose(self) -> ComposeResult:
          yield Header(show_clock=False)
          title = self.item.candidate.get("title") or "(untitled)"
          with Vertical(id="setup-body"):
              yield Label(f"Item {self.index + 1}: {title}", id="setup-title")
              with Horizontal():
                  with RadioSet(id="fmt"):
                      yield RadioButton("carousel", value=True, id="fmt-carousel")
                      yield RadioButton("video", id="fmt-video")
                  with RadioSet(id="ratio"):
                      yield RadioButton("vertical", value=True, id="ratio-vertical")
                      yield RadioButton("portrait", id="ratio-portrait")
                      yield RadioButton("square", id="ratio-square")
              # Slide count (carousel only; writes total_slides into the produce config).
              yield Label("Slides (carousel only):")
              yield Input(value="3", id="slide-count")
              yield Label("Ranking templates…", id="rank-status")
              yield OptionList(id="template-picker")
              yield Label("", id="rejected-list")
              yield Label("", id="reject-detail")
          yield Footer()

      def on_mount(self) -> None:
          self._rank_worker()

      def _chosen_fmt(self) -> str:
          fmt_set = self.query_one("#fmt", RadioSet)
          pressed = fmt_set.pressed_button
          return pressed.label.plain if pressed else "carousel"

      def _chosen_ratio(self) -> str:
          ratio_set = self.query_one("#ratio", RadioSet)
          pressed = ratio_set.pressed_button
          return pressed.label.plain if pressed else "vertical"

      def _slide_count(self) -> int | None:
          """Slide count, carousel only; None for video. Defaults to 3, min 1."""
          if self._chosen_fmt() != "carousel":
              return None
          raw = self.query_one("#slide-count", Input).value.strip()
          try:
              return max(1, int(raw))
          except ValueError:
              return 3

      def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
          # Re-rank whenever format OR ratio changes (§3.2: ratio fixed before rank).
          if event.radio_set.id in ("fmt", "ratio"):
              self._rank_worker()

      def _rank_report(self):
          """SetupScreen's OWN report sink — updates #rank-status (critic major fix).

          rank_templates emits ('rank','scoring N…',None) then
          ('rank','ranked: <top>',1.0); both land on the rank-status label.
          """
          def report(stage: str, message: str, pct=None) -> None:
              self.app.call_from_thread(self._set_rank_status, message)

          return report

      def _set_rank_status(self, message: str) -> None:
          self.query_one("#rank-status", Label).update(message)

      def _rank_worker(self):
          from textual import work

          fmt = self._chosen_fmt()
          ratio = self._chosen_ratio()

          @work(thread=True, exclusive=True, group="rank")
          def _run(self=self, fmt=fmt, ratio=ratio):
              # Registry is cached once on RunState (no per-toggle re-glob).
              templates = self.app.run_state.templates
              eligible, rejected = hard_filter(self.item.candidate, templates, fmt, ratio)
              report = self._rank_report()
              rankings = rank_templates(self.item.candidate, eligible, fmt, report)
              self.app.call_from_thread(self._on_ranked, rankings, rejected)

          return _run()

      def _on_ranked(self, rankings: list[dict], rejected: list) -> None:
          self._rankings = rankings
          self._rejected = rejected
          picker = self.query_one("#template-picker", OptionList)
          picker.clear_options()
          for r in rankings:
              picker.add_option(Option(ranked_label(r), id=r["template"]))
          if rankings:
              picker.highlighted = 0  # top pre-selected
          status = self.query_one("#rank-status", Label)
          status.update(f"{len(rankings)} templates ranked — ↑↓ override, enter confirm, ? why greyed")
          rej_lines = [rejected_label(t.name, reason) for (t, reason) in rejected]
          self.query_one("#rejected-list", Label).update("\n".join(rej_lines))

      def _selected_template(self) -> str | None:
          picker = self.query_one("#template-picker", OptionList)
          idx = picker.highlighted
          if idx is None or idx < 0 or idx >= len(self._rankings):
              return None
          return self._rankings[idx]["template"]

      def action_confirm(self) -> None:
          name = self._selected_template()
          if name is None:
              self.query_one("#rank-status", Label).update("no eligible template — press s to skip")
              return
          self.app.setup_confirmed(
              self._chosen_fmt(),
              self._chosen_ratio(),
              name,
              self._slide_count(),
          )

      def action_skip(self) -> None:
          self.app.setup_skipped()

      def action_explain(self) -> None:
          """? — show the first rejected template's filter reason (§4 / D10)."""
          if not self._rejected:
              self.query_one("#reject-detail", Label).update("no greyed templates")
              return
          template, reason = self._rejected[0]
          self.query_one("#reject-detail", Label).update(f"{template.name}: {reason}")
  ```

  Note (D10 §3.2): `hard_filter` is called as `hard_filter(candidate, templates, fmt, ratio)` — Group C's `hard_filter` accepts the chosen `ratio` so the ratio-mismatch rule (`template.ratios and ratio not in template.ratios`, per contracts §6) is evaluated against the SAME ratio `produce()` will pass. The ratio is fixed on this screen (the format/ratio radios) BEFORE ranking runs, and `setup_confirmed` then stores it under the canonical key `item.candidate["ratio"]` — the exact key `engine.produce()` reads. Confirm the final `hard_filter` signature in `scripts/pipeline/ranking.py` and match it exactly.

- [ ] **Step 3: Run the test (expected PASS).**
  ```bash
  .venv/bin/python -m pytest tests/test_tui_setup.py -v
  ```
  Expected: 3 passed.

- [ ] **Step 4: Commit.**
  ```bash
  git add scripts/tui/screens/setup.py tests/test_tui_setup.py
  git commit -m "tui: add Screen 3 setup (format+ratio+slides, own rank sink, ? reason, ratio-before-rank)"
  ```

---

### Task E.7: Screen 4 — Batch dashboard with `set_interval` stall tick, ProgressBar, and real cancel

One row per queued item: status glyph · title · format · stage · progress · ⏱ timer. A per-row `ProgressBar` is driven by `item.pct` when not None (enrich emits 0.2/0.5/0.8); produce is indeterminate so the bar switches to pulse (§4 / D10). The App's 1s tick (Task E.4) calls `refresh_rows(now)` here, computing `idle = monotonic() - item.last_update` for each active item and applying `stall_badge` to drive the timer cell + row styling. `l` toggles a log pane, `c` cancels the active item (sets its `cancel_event` so `produce()` terminates the orchestrator subprocess — D8), `q` quits.

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/screens/dashboard.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_tui_dashboard.py`

Steps:

- [ ] **Step 1: Write the failing test for the pure tick-cell helpers.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_tui_dashboard.py`:
  ```python
  from __future__ import annotations

  from scripts.pipeline.state import ItemState
  from scripts.tui.screens.dashboard import glyph_for, timer_cell


  def test_glyph_per_stage():
      assert glyph_for("queued") == "—"
      assert glyph_for("rank") == "▶"
      assert glyph_for("enrich") == "▶"
      assert glyph_for("produce") == "▶"
      assert glyph_for("done") == "✓"
      assert glyph_for("error") == "✗"
      assert glyph_for("cancelled") == "⊘"


  def test_timer_cell_inactive_item_blank():
      # done / queued / error / cancelled are not "active" -> no live timer
      item = ItemState(candidate={}, stage="done", last_update=100.0)
      assert timer_cell(item, now=200.0) == ""


  def test_timer_cell_active_normal_shows_message():
      item = ItemState(candidate={}, stage="enrich", message="drafting…", last_update=195.0)
      # idle = 5s -> normal -> spinner stand-in + message
      cell, kind = timer_cell(item, now=200.0, with_kind=True)
      assert kind == "normal"
      assert "drafting" in cell


  def test_timer_cell_active_working_badge():
      item = ItemState(candidate={}, stage="produce", message="x", last_update=185.0)
      cell, kind = timer_cell(item, now=200.0, with_kind=True)  # idle 15s
      assert kind == "working"
      assert "working" in cell
      assert "15s" in cell


  def test_timer_cell_active_stalled_badge():
      item = ItemState(candidate={}, stage="produce", message="x", last_update=160.0)
      cell, kind = timer_cell(item, now=200.0, with_kind=True)  # idle 40s
      assert kind == "stalled"
      assert "stalled" in cell
      assert "40s" in cell
  ```
  Run it (expected FAIL):
  ```bash
  .venv/bin/python -m pytest tests/test_tui_dashboard.py -v
  ```

- [ ] **Step 2: Implement Screen 4.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/screens/dashboard.py`:
  ```python
  """Screen 4 — Batch dashboard. One row per item, sequential execution, live stall
  detection driven by the App's 1s tick (refresh_rows), a per-row ProgressBar fed by
  item.pct, and a real cancel that terminates the orchestrator subprocess (D8).
  """
  from __future__ import annotations

  import time

  from textual.app import ComposeResult
  from textual.containers import Vertical
  from textual.screen import Screen
  from textual.widgets import DataTable, Footer, Header, Log, ProgressBar

  from scripts.pipeline.state import ItemState, stall_badge

  # Stages where a live ⏱ timer / progress is meaningful (worker mid-flight).
  _ACTIVE_STAGES = ("rank", "enrich", "produce")

  _GLYPHS = {
      "queued": "—",
      "rank": "▶",
      "enrich": "▶",
      "produce": "▶",
      "done": "✓",
      "error": "✗",
      "cancelled": "⊘",
  }


  def glyph_for(stage: str) -> str:
      """Status glyph for an item stage (pure)."""
      return _GLYPHS.get(stage, "—")


  def timer_cell(item: ItemState, now: float, with_kind: bool = False):
      """Render the ⏱ cell for an item given `now` (monotonic seconds).

      Inactive items (done/queued/error/cancelled) -> "" (no live timer).
      Active items -> stall_badge text, or spinner-stand-in + message when normal.
      Returns the cell string, or (cell, kind) when with_kind=True.
      """
      if item.stage not in _ACTIVE_STAGES:
          return ("", "normal") if with_kind else ""
      idle = now - item.last_update
      kind, text = stall_badge(idle)
      cell = text if text else f"● {item.message}"  # ● message when normal
      return (cell, kind) if with_kind else cell


  class DashboardScreen(Screen):
      BINDINGS = [
          ("l", "toggle_log", "Log"),
          ("c", "cancel", "Cancel item"),
          ("q", "quit", "Quit"),
      ]

      def __init__(self) -> None:
          super().__init__()
          self._row_keys: list = []
          self._log_visible = False

      def compose(self) -> ComposeResult:
          yield Header(show_clock=False)
          with Vertical():
              table = DataTable(id="dash-table", cursor_type="row")
              table.add_columns("", "title", "format", "stage", "timer")
              yield table
              # Single shared ProgressBar for the active item (§4 / D10).
              bar = ProgressBar(total=100, id="dash-progress", show_eta=False)
              yield bar
              log = Log(id="dash-log")
              log.display = False
              yield log
          yield Footer()

      def on_mount(self) -> None:
          table = self.query_one("#dash-table", DataTable)
          for item in self.app.run_state.queue:
              key = table.add_row(*self._row_cells(item, time.monotonic()))
              self._row_keys.append(key)
          # Render once immediately; the App's 1s tick drives subsequent refreshes.
          self.refresh_rows(time.monotonic())

      def _row_cells(self, item: ItemState, now: float) -> tuple[str, str, str, str, str]:
          title = item.candidate.get("title") or "(untitled)"
          if len(title) > 40:
              title = title[:39] + "…"
          return (
              glyph_for(item.stage),
              title,
              item.format or "?",
              item.stage,
              timer_cell(item, now=now),
          )

      def refresh_rows(self, now: float) -> None:
          """Called by AutopilotApp._app_tick every 1s. One subtraction per item (§5.3)."""
          table = self.query_one("#dash-table", DataTable)
          for key, item in zip(self._row_keys, self.app.run_state.queue):
              cells = self._row_cells(item, now)
              for col, value in zip(table.columns, cells):
                  table.update_cell(key, col, value)
          self._update_progress()
          active = self._active_item()
          if active is not None and self._log_visible:
              self.query_one("#dash-log", Log).write_line(active.message)

      def _update_progress(self) -> None:
          """Drive the ProgressBar from the active item's pct; pulse if indeterminate."""
          bar = self.query_one("#dash-progress", ProgressBar)
          active = self._active_item()
          if active is None:
              bar.update(total=100, progress=0)
              return
          if active.pct is None:
              # Indeterminate stage (produce subprocess) -> pulse.
              bar.update(total=None)
          else:
              bar.update(total=100, progress=int(active.pct * 100))

      def _active_item(self) -> ItemState | None:
          for item in self.app.run_state.queue:
              if item.stage in _ACTIVE_STAGES:
                  return item
          return None

      def _active_index(self) -> int | None:
          for i, item in enumerate(self.app.run_state.queue):
              if item.stage in _ACTIVE_STAGES:
                  return i
          return None

      def action_toggle_log(self) -> None:
          self._log_visible = not self._log_visible
          self.query_one("#dash-log", Log).display = self._log_visible

      def action_cancel(self) -> None:
          """c — cancel the active item: flip its label AND fire the cancel Event so
          produce() terminates the orchestrator subprocess (D8)."""
          idx = self._active_index()
          if idx is None:
              return
          item = self.app.run_state.queue[idx]
          item.stage = "cancelled"
          item.warnings.append("cancelled by user")
          # App sets the item's cancel_event (produce -> proc.terminate) + cancels the group.
          self.app.request_cancel(idx)

      def action_quit(self) -> None:
          self.app.exit()
  ```

- [ ] **Step 3: Run the test (expected PASS).**
  ```bash
  .venv/bin/python -m pytest tests/test_tui_dashboard.py -v
  ```
  Expected: 5 passed.

- [ ] **Step 4: Commit.**
  ```bash
  git add scripts/tui/screens/dashboard.py tests/test_tui_dashboard.py
  git commit -m "tui: add Screen 4 dashboard (stall tick, ProgressBar, real subprocess cancel via cancel_event)"
  ```

---

### Task E.8: Screen 5 — Results summary

A `DataTable` summarizing each item: status · title · output dir · warnings. `o` opens the highlighted item's output folder (via `open` on macOS, `xdg-open` elsewhere). `q` quits.

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/screens/results.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_tui_results.py`

Steps:

- [ ] **Step 1: Write the failing test for the pure results-row formatter.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_tui_results.py`:
  ```python
  from __future__ import annotations

  from scripts.pipeline.state import ItemState
  from scripts.tui.screens.results import result_row


  def test_result_row_done_with_output():
      item = ItemState(
          candidate={"title": "Post A"},
          stage="done",
          output_dir="/out/autopilot/a",
      )
      status, title, out, warn = result_row(item)
      assert status == "✓ done"
      assert title == "Post A"
      assert out == "/out/autopilot/a"
      assert warn == ""


  def test_result_row_error_no_output():
      item = ItemState(candidate={"title": "Post B"}, stage="error")
      status, title, out, warn = result_row(item)
      assert status == "✗ error"
      assert out == "—"


  def test_result_row_warnings_joined():
      item = ItemState(
          candidate={"title": "C"},
          stage="done",
          output_dir="/o",
          warnings=["video couldn't download — used screenshot", "x"],
      )
      _status, _title, _out, warn = result_row(item)
      assert "video couldn't download" in warn
      assert "; " in warn
  ```
  Run it (expected FAIL):
  ```bash
  .venv/bin/python -m pytest tests/test_tui_results.py -v
  ```

- [ ] **Step 2: Implement Screen 5.** Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/tui/screens/results.py`:
  ```python
  """Screen 5 — Results. Per-item summary table; `o` opens an output folder."""
  from __future__ import annotations

  import subprocess
  import sys

  from textual.app import ComposeResult
  from textual.screen import Screen
  from textual.widgets import DataTable, Footer, Header, Label

  from scripts.pipeline.state import ItemState

  _STATUS = {
      "done": "✓ done",
      "error": "✗ error",
      "cancelled": "⊘ cancelled",
  }


  def result_row(item: ItemState) -> tuple[str, str, str, str]:
      """Format one ItemState into the results display cells (pure)."""
      status = _STATUS.get(item.stage, item.stage)
      title = item.candidate.get("title") or "(untitled)"
      out = item.output_dir or "—"
      warn = "; ".join(item.warnings) if item.warnings else ""
      return (status, title, out, warn)


  class ResultsScreen(Screen):
      BINDINGS = [
          ("o", "open", "Open output"),
          ("q", "quit", "Quit"),
      ]

      def __init__(self) -> None:
          super().__init__()
          self._row_keys: list = []

      def compose(self) -> ComposeResult:
          yield Header(show_clock=False)
          yield Label("Results", id="results-title")
          table = DataTable(id="results-table", cursor_type="row")
          table.add_columns("status", "title", "output", "warnings")
          yield table
          yield Footer()

      def on_mount(self) -> None:
          table = self.query_one("#results-table", DataTable)
          for item in self.app.run_state.queue:
              key = table.add_row(*result_row(item))
              self._row_keys.append(key)

      def action_open(self) -> None:
          table = self.query_one("#results-table", DataTable)
          row = table.cursor_row
          if row is None or row < 0 or row >= len(self.app.run_state.queue):
              return
          item = self.app.run_state.queue[row]
          if not item.output_dir:
              return
          opener = "open" if sys.platform == "darwin" else "xdg-open"
          subprocess.Popen([opener, item.output_dir])

      def action_quit(self) -> None:
          self.app.exit()
  ```

- [ ] **Step 3: Run the test (expected PASS).**
  ```bash
  .venv/bin/python -m pytest tests/test_tui_results.py -v
  ```
  Expected: 3 passed.

- [ ] **Step 4: Commit.**
  ```bash
  git add scripts/tui/screens/results.py tests/test_tui_results.py
  git commit -m "tui: add Screen 5 results summary (output dirs + warnings, open folder)"
  ```

---

### Task E.9: Pilot smoke test — boot the app with a stubbed engine, assert dashboard reaches `done`

A `Pilot`-based end-to-end smoke test (spec §7): boot `AutopilotApp(engine=stub)` (D5 ctor), drive Start → queue one candidate → confirm template → and assert the dashboard item reaches `done`. The stub makes discover/enrich/produce instant so the test is deterministic and fast, and exposes `produce(..., cancel_event=None)` + `CancelledError` so the app's worker contract (D8) holds.

**Prerequisite (critic minor):** depends on Group A's 8 backfilled `renderer/templates/*/template.yaml` sidecars — the app loads the real registry once at startup and Screen 3 ranks it. The carousel templates must be eligible for `fmt="carousel"` so the fallback ranker returns a non-empty list and the picker is populated.

**Files**
- Create: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_tui_smoke.py`

Steps:

- [ ] **Step 1: Verify the Pilot API on the pinned version before writing the test.**
  ```bash
  .venv/bin/python - <<'PY'
  from textual.app import App
  from textual.pilot import Pilot
  print("has run_test:", hasattr(App, "run_test"))
  print("Pilot methods:", [m for m in ("press", "pause", "click") if hasattr(Pilot, m)])
  PY
  ```
  Expected: `has run_test: True` and Pilot exposes `press`/`pause`/`click`. If `run_test` or `pause` is absent, READ the Textual testing docs (`https://textual.textualize.io/guide/testing/`) and adapt; the test below targets the stable `App.run_test()` + `pilot.pause()` API on 8.2.7.

- [ ] **Step 2: Write the smoke test.** This stub points `TEMPLATES_DIR` at the REAL `renderer/templates/` so the app's startup `load_templates` (Task E.4) and Screen 3's ranking see the 8 backfilled sidecars. Write `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_tui_smoke.py`:
  ```python
  """Pilot smoke test: boot the app with a stubbed engine and assert the dashboard
  item reaches 'done'. No real Playwright / Claude / subprocess (§7).

  Prereq: Group A's 8 renderer/templates/*/template.yaml sidecars exist — the app
  loads the real registry once and Screen 3 ranks it.
  """
  from __future__ import annotations

  import threading
  import types
  from pathlib import Path

  import pytest

  from scripts.tui.app import AutopilotApp

  REPO_ROOT = Path(__file__).resolve().parents[1]
  REAL_TEMPLATES = REPO_ROOT / "renderer" / "templates"


  class _StubCancelledError(Exception):
      pass


  def _stub_engine() -> types.SimpleNamespace:
      """A drop-in replacement for pipeline.engine: instant, deterministic stages."""

      def discover(sources, report):
          report("discover", "found 1 candidate", 1.0)
          return [{
              "id": "p1", "title": "Stub post", "url": "u1", "score": 42,
              "media_type": "image", "source_handle": "r/LocalLLaMA",
              "text_length": "short", "has_screenshot": True, "body": "b",
          }]

      def enrich(candidate, fmt, report):
          report("enrich", "enriched", 1.0)
          candidate["draft"] = {"headline": "H"}
          return candidate

      def produce(item_or_candidate, template, fmt, report, cancel_event=None):
          report("produce", "rendered", None)
          return Path("/tmp/out/p1")

      return types.SimpleNamespace(
          discover=discover,
          enrich=enrich,
          produce=produce,
          CancelledError=_StubCancelledError,
          TEMPLATES_DIR=REAL_TEMPLATES,
      )


  @pytest.fixture
  def app():
      return AutopilotApp(engine=_stub_engine())


  async def test_dashboard_reaches_done(app):
      from scripts.tui.screens.candidates import CandidatesScreen
      from scripts.tui.screens.dashboard import DashboardScreen
      from scripts.tui.screens.setup import SetupScreen

      async with app.run_test() as pilot:
          # Screen 1 -> press START.
          await pilot.press("enter")
          await pilot.pause()
          # Discovery worker fills the candidate pool.
          while not isinstance(app.screen, CandidatesScreen):
              await pilot.pause()
          while not app.run_state.candidates:
              await pilot.pause()
          # Screen 2 -> select the cursor row + queue.
          await pilot.press("space")
          await pilot.press("enter")
          await pilot.pause()
          # Screen 3 -> wait for ranking, confirm.
          while not isinstance(app.screen, SetupScreen):
              await pilot.pause()
          setup = app.screen
          for _ in range(50):
              if setup._rankings:
                  break
              await pilot.pause(0.05)
          await pilot.press("enter")
          await pilot.pause()
          # Screen 4 -> the production worker drives the item to done.
          while not isinstance(app.screen, DashboardScreen):
              await pilot.pause()
          item = app.run_state.queue[0]
          for _ in range(100):
              if item.stage in ("done", "error"):
                  break
              await pilot.pause(0.05)
          assert item.stage == "done", f"item stalled at stage={item.stage} msg={item.message}"
          assert item.output_dir == "/tmp/out/p1"
  ```

- [ ] **Step 3: Run the smoke test.** The default `fmt` is `carousel`, so Screen 3 ranks the 4 carousel templates against the stub candidate; with no `ANTHROPIC_API_KEY` the deterministic fallback in `rank_templates` returns one dict per eligible template, so the picker is non-empty and `enter` confirms. Ensure the key is unset for a deterministic run.
  ```bash
  ANTHROPIC_API_KEY= .venv/bin/python -m pytest tests/test_tui_smoke.py -v
  ```
  Expected: 1 passed. If the test hangs at the Screen-3 wait, the ranking fallback returned an empty list — confirm the 8 `renderer/templates/*/template.yaml` sidecars exist (Group A backfill, D7) and that `hard_filter` keeps the carousel templates eligible for `fmt="carousel"`. If `App.run_test()` raises a "headless driver" error, confirm you are on the version probed in Task E.1 (Textual's test driver runs headless by default — no `TEXTUAL` env var needed).

- [ ] **Step 4: Run the whole TUI test suite to confirm nothing regressed.**
  ```bash
  ANTHROPIC_API_KEY= .venv/bin/python -m pytest tests/test_run_state.py tests/test_reporting.py tests/test_tui_start.py tests/test_tui_footer.py tests/test_tui_candidates.py tests/test_tui_setup.py tests/test_tui_dashboard.py tests/test_tui_results.py tests/test_tui_smoke.py -v
  ```
  Expected: all pass (3 + 3 + 3 + 4 + 3 + 3 + 5 + 3 unit = 27 unit + 1 smoke = 28 tests).

- [ ] **Step 5: Commit.**
  ```bash
  git add tests/test_tui_smoke.py
  git commit -m "tui: add Pilot smoke test (stubbed engine -> dashboard reaches done)"
  ```

---


## Group F — Entry Point & Docs

### Task F.1: Thin entry — `--no-tui` headless flow over the engine

**Goal:** Replace today's `input()`-based `scripts/autopilot.py` with a thin entry point. Default launches the Textual app (built in Group E); `--no-tui` runs a small non-interactive headless flow against the engine with `report=print`. The entry must NOT duplicate engine logic — it imports `discover`, `enrich`, `produce`, `hard_filter`, `rank_templates`, `load_templates`, `TEMPLATES_DIR` from the `scripts.pipeline` package (Groups B/C/D) and orchestrates them.

> **Preconditions:**
> - Requires the Group A test harness (`tests/conftest.py` puts the repo root on `sys.path`; `tests/__init__.py`; `pytest.ini`; `scripts/__init__.py`). Group F MUST NOT create or overwrite any of these.
> - Group B/C/D provide the engine package: `scripts/pipeline/{__init__.py,engine.py,sources.py,registry.py,ranking.py,state.py}`. This task only wires the entry around those contracts; it adds no new engine behavior.
> - Group E provides `scripts/tui/app.py` with `class AutopilotApp(App)` whose constructor is `__init__(self, engine=None, initial_args=None)` (D5). This task only calls it.

**Files**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/autopilot.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_entry_headless.py`

**Steps**

- [ ] **Step 1: Write the failing test for `run_headless` (no candidates path).** This proves the headless flow exists, calls `discover` with the assembled `sources` dict, and returns an int exit code without touching a terminal. We import the entry as `scripts.autopilot` (the Group A harness already put the repo root on `sys.path` — per D1/D2, the test does NOT manipulate `sys.path` itself) and monkeypatch the engine functions so the test never hits Playwright/Claude/subprocess.

  Create `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_entry_headless.py`:

  ```python
  from __future__ import annotations

  import importlib

  import pytest


  @pytest.fixture
  def autopilot():
      """Import scripts/autopilot.py via the `scripts.` package prefix (D1).

      The Group A harness (tests/conftest.py) already places the repo root on
      sys.path, so no sys.path manipulation happens here. We reload to get a
      fresh module object each test so monkeypatch.setattr is isolated.
      """
      mod = importlib.import_module("scripts.autopilot")
      return importlib.reload(mod)


  def test_run_headless_no_candidates_returns_zero(autopilot, monkeypatch, capsys):
      calls = {}

      def fake_discover(sources, report):
          calls["sources"] = sources
          report("discover", "found 0 candidates", 1.0)
          return []

      monkeypatch.setattr(autopilot, "discover", fake_discover)

      args = autopilot.build_parser().parse_args(
          ["--no-tui", "--subreddits", "LocalLLaMA,singularity"]
      )
      code = autopilot.run_headless(args)

      assert code == 0
      assert calls["sources"] == {
          "reddit_subs": ["r/LocalLLaMA", "r/singularity"],
          "rss_feeds": False,
          "pasted_url": None,
      }
      out = capsys.readouterr().out
      assert "found 0 candidates" in out
  ```

  Run it (expected FAIL — `scripts.autopilot` has no `build_parser`/`run_headless`/`discover` yet):

  ```
  .venv/bin/python -m pytest tests/test_entry_headless.py::test_run_headless_no_candidates_returns_zero -v
  ```

- [ ] **Step 2: Rewrite `scripts/autopilot.py` as the thin entry (minimal impl).** Full replacement file. Per D1, the repo root is on `sys.path` (via the Group A harness for tests, and via the `if __name__` guard for direct CLI runs) and ALL project imports use the `scripts.` prefix. It builds the `sources` dict from CLI flags and runs the headless flow. `report` is literally `print` (assignable to the `Report` alias). For each discovered candidate it: hard-filters templates for the chosen format, ranks survivors, picks index 0 (non-interactive), enriches, then produces — flipping to a printed error on exception so one bad item never kills the batch (spec §5.4). The `--post-url` fast path builds a single `pasted_url`-source `sources` dict.

  Replace the entire contents of `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/autopilot.py` with:

  ```python
  #!/usr/bin/env python3
  """
  autopilot.py — thin entry point for the content pipeline.

  Default: launch the full-screen Textual TUI (scripts/tui/app.py).
  --no-tui: run a small non-interactive headless flow against the engine with
            report=print (preserves a testable, terminal-free path).
  --post-url URL: fast path — skip discovery, use a single pasted URL.

  All stage logic lives in scripts/pipeline/ (the engine). This file only wires
  CLI flags into the engine; it must not duplicate engine behavior.

  Import scheme (D1): the REPO ROOT is on sys.path and every project import uses
  the `scripts.` prefix, so `scripts.fetch_reddit` / `scripts.auto_draft` resolve
  to a SINGLE module object shared with the engine (lets tests monkeypatch once).
  """

  from __future__ import annotations

  import argparse
  import logging
  import sys
  from pathlib import Path

  # Ensure the repo root (parent of scripts/) is importable when run directly as
  # `python scripts/autopilot.py`. Under pytest, the Group A harness already does
  # this; the guard below is idempotent and adds the repo root, NOT scripts/.
  REPO_ROOT = Path(__file__).resolve().parent.parent
  if str(REPO_ROOT) not in sys.path:
      sys.path.insert(0, str(REPO_ROOT))

  from scripts.pipeline.engine import (  # noqa: E402
      TEMPLATES_DIR,
      discover,
      enrich,
      produce,
  )
  from scripts.pipeline.ranking import hard_filter, rank_templates  # noqa: E402
  from scripts.pipeline.registry import load_templates  # noqa: E402

  log = logging.getLogger("autopilot")

  DEFAULT_SUBREDDITS = [
      "LocalLLaMA",
      "MachineLearning",
      "artificial",
      "singularity",
      "StableDiffusion",
  ]


  def build_parser() -> argparse.ArgumentParser:
      parser = argparse.ArgumentParser(
          description="Autopilot: discover -> rank -> enrich -> produce"
      )
      parser.add_argument(
          "--no-tui", action="store_true",
          help="Run headless (report=print) instead of launching the TUI",
      )
      parser.add_argument(
          "--subreddits", type=str, default=None,
          help="Comma-separated subreddit list (default: AI-related subs)",
      )
      parser.add_argument(
          "--rss", action="store_true",
          help="Include candidates from the latest data/raw/*.jsonl (read-only)",
      )
      parser.add_argument(
          "--post-url", type=str, default=None,
          help="Fast path: skip discovery, use this single URL",
      )
      parser.add_argument(
          "--format", choices=("carousel", "video"), default="carousel",
          help="Output format for the headless flow (default: carousel)",
      )
      parser.add_argument("-v", "--verbose", action="store_true")
      return parser


  def build_sources(args: argparse.Namespace) -> dict:
      """Assemble the Screen-1 sources dict from CLI flags.

      Matches the sources schema in contracts §5:
          {"reddit_subs": list[str], "rss_feeds": bool, "pasted_url": str | None}
      """
      if args.post_url:
          return {"reddit_subs": [], "rss_feeds": False, "pasted_url": args.post_url}
      raw = args.subreddits.split(",") if args.subreddits else DEFAULT_SUBREDDITS
      subs = [f"r/{_strip_sub_prefix(s)}" for s in raw if s.strip()]
      return {"reddit_subs": subs, "rss_feeds": bool(args.rss), "pasted_url": None}


  def _strip_sub_prefix(s: str) -> str:
      """Normalize a subreddit token to its bare name.

      NOTE: str.lstrip(chars) strips a CHARACTER SET, not a prefix, so
      "r/rust".lstrip("r/") would wrongly yield "ust". Strip the "r/" prefix
      explicitly (mirrors read_reddit's `sub[2:] if sub.startswith("r/")` in
      scripts/pipeline/sources.py).
      """
      s = s.strip()
      if s.startswith("r/"):
          s = s[2:]
      return s.lstrip("/")


  def run_headless(args: argparse.Namespace) -> int:
      """Non-interactive engine flow with report=print. Returns a process code.

      Mirrors the §5.1 run end-to-end but auto-picks the top-ranked template
      (no prompts). One failing item is reported and skipped; the batch continues
      (spec §5.4). Exits non-zero only when EVERY candidate failed.
      """
      report = print
      fmt = args.format
      sources = build_sources(args)

      candidates = discover(sources, report)
      if not candidates:
          return 0

      templates = load_templates(TEMPLATES_DIR)
      failures = 0
      for candidate in candidates:
          eligible, _rejected = hard_filter(candidate, templates, fmt)
          if not eligible:
              report("error", f"no eligible template for {candidate.get('url', '?')}", None)
              failures += 1
              continue
          rankings = rank_templates(candidate, eligible, fmt, report)
          top_name = rankings[0]["template"]
          template = next(t for t in eligible if t.name == top_name)
          try:
              enriched = enrich(candidate, fmt, report)
              out = produce(enriched, template, fmt, report)
              report("done", str(out), 1.0)
          except Exception as e:  # noqa: BLE001 — one bad item never kills the batch
              report("error", str(e), None)
              failures += 1
              continue

      return 1 if failures and failures == len(candidates) else 0


  def run_tui(args: argparse.Namespace) -> int:
      """Launch the Textual app. Imported lazily so --no-tui never needs textual."""
      from scripts.tui.app import AutopilotApp

      AutopilotApp(initial_args=args).run()
      return 0


  def main(argv: list[str] | None = None) -> int:
      args = build_parser().parse_args(argv)
      logging.basicConfig(
          level=logging.DEBUG if args.verbose else logging.INFO,
          format="%(levelname)s: %(message)s",
      )
      if args.no_tui:
          return run_headless(args)
      return run_tui(args)


  if __name__ == "__main__":
      sys.exit(main())
  ```

  > **D1 note:** `produce(enriched, template, fmt, report)` calls the canonical signature `produce(item_or_candidate, template, fmt, report, cancel_event=None)` (D8) — `cancel_event` is optional and defaults to `None`, so the headless path never needs it. Do not pass a `cancel_event` here; the dashboard (Group E) is the only caller that supplies one.

  Run the test (expected PASS):

  ```
  .venv/bin/python -m pytest tests/test_entry_headless.py::test_run_headless_no_candidates_returns_zero -v
  ```

- [ ] **Step 3: Commit.**

  ```
  git add scripts/autopilot.py tests/test_entry_headless.py
  git commit -m "autopilot: thin entry — --no-tui headless flow over engine"
  ```

---

### Task F.2: Headless flow ranks, enriches, produces one candidate (happy path + failing-item-continues)

**Goal:** Prove the headless loop wires the engine contracts in the right order and feeds the top-ranked template into `produce()`, and that one failing item never kills the batch (spec §5.4). Everything external is monkeypatched, so the tests are terminal-free and fast.

> **Precondition:** Requires the Group A test harness and Task F.1's `run_headless`/`build_sources`.

**Files**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_entry_headless.py`
- (No production change — `run_headless` from Task F.1 already supports these.)

**Steps**

- [ ] **Step 1: Write the failing test for the one-candidate happy path.** It stubs `discover` to return a single candidate, `load_templates` to return one fake `Template`, `hard_filter` to pass it through, `rank_templates` to score it, and `enrich`/`produce` to record their inputs. It asserts `produce` received the exact `Template` named by the top ranking and that the returned output path is reported as `done`.

  Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_entry_headless.py`:

  ```python
  def test_run_headless_one_candidate_produces(autopilot, monkeypatch, capsys):
      from pathlib import Path
      from types import SimpleNamespace

      candidate = {"url": "https://example.com/a", "title": "A post", "media_type": "image"}
      fake_template = SimpleNamespace(name="carousel-cover", kind="carousel")
      order = []

      monkeypatch.setattr(
          autopilot, "discover", lambda sources, report: [candidate]
      )
      monkeypatch.setattr(
          autopilot, "load_templates", lambda templates_dir: [fake_template]
      )
      monkeypatch.setattr(
          autopilot, "hard_filter",
          lambda c, templates, fmt: (list(templates), []),
      )

      def fake_rank(c, templates, fmt, report):
          order.append("rank")
          return [{"template": "carousel-cover", "score": 4.0, "reason": "fit"}]

      def fake_enrich(c, fmt, report):
          order.append("enrich")
          return c

      def fake_produce(item_or_candidate, template, fmt, report):
          order.append("produce")
          assert template is fake_template
          return Path("/tmp/output/autopilot/abc")

      monkeypatch.setattr(autopilot, "rank_templates", fake_rank)
      monkeypatch.setattr(autopilot, "enrich", fake_enrich)
      monkeypatch.setattr(autopilot, "produce", fake_produce)

      args = autopilot.build_parser().parse_args(["--no-tui", "--format", "carousel"])
      code = autopilot.run_headless(args)

      assert code == 0
      assert order == ["rank", "enrich", "produce"]
      assert "/tmp/output/autopilot/abc" in capsys.readouterr().out
  ```

  Run it (expected PASS — `run_headless` already implements this order):

  ```
  .venv/bin/python -m pytest tests/test_entry_headless.py::test_run_headless_one_candidate_produces -v
  ```

  > If this FAILS, fix `run_headless` in `scripts/autopilot.py` so the call order is exactly `hard_filter -> rank_templates -> enrich -> produce` and the chosen `Template` is the one whose `.name` equals `rankings[0]["template"]`. Do not change the test.

- [ ] **Step 2: Add the failing-item-continues test (spec §5.4).** Two candidates; `produce` raises on the first and succeeds on the second. The run must report an `error`, continue, and exit `0` (because not all items failed).

  Append to the same test file:

  ```python
  def test_run_headless_one_failure_continues(autopilot, monkeypatch, capsys):
      from pathlib import Path
      from types import SimpleNamespace

      c1 = {"url": "https://example.com/1", "title": "one", "media_type": "image"}
      c2 = {"url": "https://example.com/2", "title": "two", "media_type": "image"}
      fake_template = SimpleNamespace(name="carousel-cover", kind="carousel")
      produced = []

      monkeypatch.setattr(autopilot, "discover", lambda sources, report: [c1, c2])
      monkeypatch.setattr(autopilot, "load_templates", lambda d: [fake_template])
      monkeypatch.setattr(
          autopilot, "hard_filter", lambda c, templates, fmt: (list(templates), [])
      )
      monkeypatch.setattr(
          autopilot, "rank_templates",
          lambda c, t, fmt, r: [{"template": "carousel-cover", "score": 3.0, "reason": "x"}],
      )
      monkeypatch.setattr(autopilot, "enrich", lambda c, fmt, r: c)

      def fake_produce(item, template, fmt, report):
          if item["url"].endswith("/1"):
              raise RuntimeError("make_carousel.py exited 2")
          produced.append(item["url"])
          return Path("/tmp/out/2")

      monkeypatch.setattr(autopilot, "produce", fake_produce)

      code = autopilot.run_headless(
          autopilot.build_parser().parse_args(["--no-tui"])
      )

      assert code == 0
      assert produced == ["https://example.com/2"]
      assert "make_carousel.py exited 2" in capsys.readouterr().out
  ```

  Run it (expected PASS):

  ```
  .venv/bin/python -m pytest tests/test_entry_headless.py::test_run_headless_one_failure_continues -v
  ```

- [ ] **Step 3: Run the whole entry test file and commit.**

  ```
  .venv/bin/python -m pytest tests/test_entry_headless.py -v
  git add tests/test_entry_headless.py
  git commit -m "autopilot: test headless happy path + failing-item-continues"
  ```

---

### Task F.3: `--post-url` fast path builds a single-URL sources dict

**Goal:** Verify the preserved `--post-url` fast path produces the exact `pasted_url`-source `sources` dict (`pasted_url` set, `reddit_subs` empty, `rss_feeds` False) so `discover` routes it to `read_url`, and that subreddit normalization trims whitespace and `r/` prefixes.

> **Precondition:** Requires the Group A test harness and Task F.1's `build_sources`.

**Files**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_entry_headless.py`
- (No production change — `build_sources` from Task F.1 already supports this.)

**Steps**

- [ ] **Step 1: Write the failing test for `build_sources` with `--post-url` and subreddit normalization.**

  Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_entry_headless.py`:

  ```python
  def test_build_sources_post_url_fast_path(autopilot):
      args = autopilot.build_parser().parse_args(
          ["--no-tui", "--post-url", "https://reddit.com/r/x/comments/y/z/"]
      )
      assert autopilot.build_sources(args) == {
          "reddit_subs": [],
          "rss_feeds": False,
          "pasted_url": "https://reddit.com/r/x/comments/y/z/",
      }


  def test_build_sources_subreddit_normalization(autopilot):
      # Includes "r/rust" — a name starting with 'r' — to prove the prefix strip
      # uses a real prefix check, not str.lstrip (which would mangle it to "ust").
      args = autopilot.build_parser().parse_args(
          ["--no-tui", "--subreddits", "r/LocalLLaMA, singularity, r/rust", "--rss"]
      )
      assert autopilot.build_sources(args) == {
          "reddit_subs": ["r/LocalLLaMA", "r/singularity", "r/rust"],
          "rss_feeds": True,
          "pasted_url": None,
      }
  ```

  Run them (expected PASS — `build_sources` strips the `r/` prefix correctly and trims whitespace; `--post-url` takes precedence):

  ```
  .venv/bin/python -m pytest tests/test_entry_headless.py::test_build_sources_post_url_fast_path tests/test_entry_headless.py::test_build_sources_subreddit_normalization -v
  ```

  > If `test_build_sources_subreddit_normalization` FAILS, confirm `build_sources` uses the `_strip_sub_prefix` helper (explicit `s[2:] if s.startswith("r/")`), NOT `str.lstrip("r/")` — the latter strips the character set `{r, /}` and would turn `"r/rust"` into `"ust"`. The `r/rust` fixture exists precisely to catch that bug.

- [ ] **Step 2: Commit.**

  ```
  git add tests/test_entry_headless.py
  git commit -m "autopilot: test --post-url fast path + subreddit normalization"
  ```

---

### Task F.4: Require the `template.yaml` sidecar in `.claude/rules/templates.md`

**Goal:** Extend the project rule so a new template now requires **three** artifacts — folder + `index.html`, the new `template.yaml` sidecar (spec §3.1), and the `TEMPLATES.md` prose entry (existing rule). Prose for humans, YAML for the engine.

> **Precondition:** Requires the Group A test harness.

**Files**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/.claude/rules/templates.md`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_entry_docs.py`

**Steps**

- [ ] **Step 1: Write the failing test asserting the rule mentions the sidecar requirement.** A docs-as-tests guard so the rule can never silently drop the requirement.

  Create `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_entry_docs.py`:

  ```python
  from __future__ import annotations

  from pathlib import Path

  REPO_ROOT = Path(__file__).resolve().parents[1]
  RULES = REPO_ROOT / ".claude" / "rules" / "templates.md"
  TEMPLATES_MD = REPO_ROOT / "renderer" / "templates" / "TEMPLATES.md"


  def test_rule_requires_template_yaml_sidecar():
      text = RULES.read_text(encoding="utf-8")
      assert "template.yaml" in text
      # The three required artifacts must all be named.
      assert "index.html" in text
      assert "TEMPLATES.md" in text
      assert "three" in text.lower()
  ```

  Run it (expected FAIL — the rule does not yet mention `template.yaml` or "three"):

  ```
  .venv/bin/python -m pytest tests/test_entry_docs.py::test_rule_requires_template_yaml_sidecar -v
  ```

- [ ] **Step 2: Add the three-artifact requirement to the rule (minimal impl).** Insert a new opening section above the existing prose-doc rule. The schema mirrors contracts §4 / D7: `orchestrator` is one of `make_video.py` | `make_carousel.py` | `make_simple_video.py`, and `carousel_kind` is `cover` | `static` | `slide` | `screenshot`.

  Edit `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/.claude/rules/templates.md` — replace the exact first line (verified byte-for-byte against the current file):

  Old:
  ```
  When creating a new template in `renderer/templates/<name>/`, always update `renderer/templates/TEMPLATES.md` with the new template's documentation. This documentation MUST include:
  ```

  New:
  ```
  When creating a new template in `renderer/templates/<name>/`, you MUST ship **three** artifacts:

  1. The template folder + `index.html` (the HyperFrames composition itself).
  2. A `renderer/templates/<name>/template.yaml` sidecar — the machine-readable registry entry the engine globs at startup (`renderer/templates/*/template.yaml`). It declares `kind` (`video`|`carousel`), `orchestrator` (`make_video.py`|`make_carousel.py`|`make_simple_video.py`), `ratios`, a `fits` block (what the template is good at — drives ranking), an `inputs` block, and — for carousel templates only — `carousel_kind` (`cover`|`static`|`slide`|`screenshot`). A malformed or missing `template.yaml` makes the template invisible to the autopilot engine (it is skipped with a logged warning), so this file is mandatory, not optional.
  3. The `renderer/templates/TEMPLATES.md` prose entry (the human-facing docs, below).

  Prose is for humans; the YAML sidecar is for the engine — keep both in sync.

  When creating a new template in `renderer/templates/<name>/`, always update `renderer/templates/TEMPLATES.md` with the new template's documentation. This documentation MUST include:
  ```

- [ ] **Step 3: Run the test (expected PASS) and commit.**

  ```
  .venv/bin/python -m pytest tests/test_entry_docs.py::test_rule_requires_template_yaml_sidecar -v
  git add .claude/rules/templates.md tests/test_entry_docs.py
  git commit -m "rules: require template.yaml sidecar as third template artifact"
  ```

---

### Task F.5: Add a "Machine-readable registry" note to `TEMPLATES.md`

**Goal:** Add a short section to `renderer/templates/TEMPLATES.md` explaining the `template.yaml` sidecar (spec §3.1) so human authors know to add it alongside their prose entry. Includes a copy-pasteable example matching the canonical schema (contracts §4 / §8, D7).

> **Precondition:** Requires the Group A test harness.

**Files**
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/renderer/templates/TEMPLATES.md`
- Modify: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_entry_docs.py`

**Steps**

- [ ] **Step 1: Write the failing test asserting TEMPLATES.md documents the sidecar.**

  Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_entry_docs.py`:

  ```python
  def test_templates_md_documents_machine_readable_registry():
      text = TEMPLATES_MD.read_text(encoding="utf-8")
      assert "Machine-readable registry" in text
      assert "template.yaml" in text
      # The example must show the load-bearing schema keys the engine reads.
      assert "orchestrator:" in text
      assert "carousel_kind:" in text
      assert "fits:" in text
  ```

  Run it (expected FAIL — TEMPLATES.md has no such section yet):

  ```
  .venv/bin/python -m pytest tests/test_entry_docs.py::test_templates_md_documents_machine_readable_registry -v
  ```

- [ ] **Step 2: Insert the "Machine-readable registry" section near the top of TEMPLATES.md (minimal impl).** The `old_string` below is the EXACT first 4 lines of the current file (verified byte-for-byte: line 3 ends in `CLIs.` and line 4 ends in `command.`). The inserted block lands between the intro and the existing `### Carousel aspect ratio` section, which is acceptable. The example is a SINGLE ` ```yaml ... ``` ` fence in the file (it appears double-nested only because this plan wraps it).

  Edit `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/renderer/templates/TEMPLATES.md` — replace the header lines:

  Old:
  ```
  # Video Templates

  Available templates for the `make-video`, `make_simple_video`, and `make_carousel` CLIs.
  Select via `template: "<name>"` in your config YAML or `--template <name>` on the command line.
  ```

  New:
  ```
  # Video Templates

  Available templates for the `make-video`, `make_simple_video`, and `make_carousel` CLIs.
  Select via `template: "<name>"` in your config YAML or `--template <name>` on the command line.

  ## Machine-readable registry (`template.yaml`)

  Every template folder also carries a `template.yaml` sidecar next to its
  `index.html`. The autopilot engine discovers templates by globbing
  `renderer/templates/*/template.yaml` at startup — **no code change is needed to
  add a template**, only the folder + `index.html` + `template.yaml` + a prose
  entry below. A malformed or missing `template.yaml` makes the template invisible
  to autopilot (it is skipped with a logged warning), so the sidecar is mandatory.

  The prose sections below are for humans; the YAML is for the engine. Keep them
  in sync.

  ```yaml
  # renderer/templates/<name>/template.yaml
  name: <name>                   # optional; if present MUST equal the folder name
  kind: carousel                 # video | carousel
  orchestrator: make_carousel.py # make_video.py | make_carousel.py | make_simple_video.py
  carousel_kind: slide           # cover | static | slide | screenshot  (carousel only)
  ratios: [square, portrait, vertical]   # subset of square|portrait|vertical; [] means "any"
  fits:                          # what the template is GOOD at — drives AI ranking
    media: [image, video]        # subset of: image, video, none
    text_length: [short, medium] # subset of: short, medium, long
    best_for: "one-line description of the ideal post for this template"
  inputs:
    needs_media: true            # false = can render with no media
    needs_tts: false
    multi_slide: true
  ```
  ```

  > Note the fenced YAML block above is itself wrapped in a fence in this plan; in TEMPLATES.md it is a single ` ```yaml ... ``` ` block. The keys/values match contracts §4 (`Template`/`TemplateFits`/`TemplateInputs`) and the D7 orchestrator map exactly.

- [ ] **Step 3: Run the test (expected PASS), run the full docs test file, and commit.**

  ```
  .venv/bin/python -m pytest tests/test_entry_docs.py -v
  git add renderer/templates/TEMPLATES.md tests/test_entry_docs.py
  git commit -m "docs: add Machine-readable registry (template.yaml) note to TEMPLATES.md"
  ```

---

### Task F.6: Smoke-check the full Group F suite

**Goal:** A single green run proving the entry refactor and the two docs guards all pass together, with no leftover `input()`-driven dead code in the entry.

> **Precondition:** Requires the Group A test harness and Tasks F.1–F.5.

**Files**
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_entry_headless.py`
- Test: `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_entry_docs.py`
- Modify (only if the guard below fails): `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/scripts/autopilot.py`

**Steps**

- [ ] **Step 1: Add a guard test that the entry no longer calls `input()`.** The old interactive flow moved into the engine/TUI (Groups B/D/E); the entry must be non-interactive.

  Append to `/Users/iamankit/Desktop/Experiments/ai-news-shorts-channel/tests/test_entry_headless.py`:

  ```python
  def test_entry_has_no_interactive_input():
      from pathlib import Path

      src = (
          Path(__file__).resolve().parents[1] / "scripts" / "autopilot.py"
      ).read_text(encoding="utf-8")
      assert "input(" not in src, "thin entry must not block on input()"
  ```

  Run it (expected PASS — the rewritten entry has no `input()` calls):

  ```
  .venv/bin/python -m pytest tests/test_entry_headless.py::test_entry_has_no_interactive_input -v
  ```

- [ ] **Step 2: Run the whole Group F suite (expected PASS).**

  ```
  .venv/bin/python -m pytest tests/test_entry_headless.py tests/test_entry_docs.py -v
  ```

- [ ] **Step 3: Commit.**

  ```
  git add tests/test_entry_headless.py
  git commit -m "autopilot: guard that thin entry stays non-interactive"
  ```

---

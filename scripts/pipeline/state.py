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

"""discovery_log.py — persist Layer-1 runs to disk so the UI can browse them
by date. Two distinct stages are saved separately:

    output/scrape/<YYYY-MM-DD>/<HHMMSS>.json      raw pool (pre filter/rank)
    output/discovery/<YYYY-MM-DD>/<HHMMSS>.json   filtered + ranked pool

Each pair shares the same timestamp so the UI can correlate them.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
SCRAPE_DIR = REPO / "output" / "scrape"
DISCOVERY_DIR = REPO / "output" / "discovery"
ENRICH_DIR = REPO / "output" / "enrich"
BATCH_DIR = REPO / "output" / "batches"

# Candidate fields worth keeping (raw dict can be huge).
_SCRAPE_KEEP = ("id", "title", "url", "source", "source_handle",
                "media_type", "media_url", "score", "num_comments")
_RANK_KEEP = _SCRAPE_KEEP + ("relevance", "relevance_reason", "final_score", "keep")


def _slim(c: dict, keys: tuple) -> dict:
    out = {k: c.get(k) for k in keys if k in c}
    mt = c.get("media_type")
    out["needs_media_download"] = (mt == "video") or (mt == "image" and not c.get("media_url"))
    return out


def _stamp(now: datetime | None):
    now = now or datetime.now(timezone.utc).astimezone()
    return now, now.strftime("%Y-%m-%d"), now.strftime("%H%M%S"), now.strftime("%H:%M:%S")


def save_scrape(pool: list[dict], *, subreddits: list[str],
                source: str = "scrape", now: datetime | None = None) -> Path:
    """Stage 1a — the RAW scraped pool, before any filtering/ranking."""
    now, date, stamp, hms = _stamp(now)
    day = SCRAPE_DIR / date
    day.mkdir(parents=True, exist_ok=True)
    path = day / f"{stamp}.json"
    cands = [_slim(c, _SCRAPE_KEEP) for c in pool]
    by_sub: dict[str, int] = {}
    for c in cands:
        by_sub[c.get("source_handle", "?")] = by_sub.get(c.get("source_handle", "?"), 0) + 1
    payload = {
        "ran_at": now.isoformat(), "date": date, "time": hms, "source": source,
        "stage": "scrape", "subreddits": subreddits, "total": len(cands),
        "by_source": by_sub, "candidates": cands,
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def _media_url(abs_path: str | None) -> str | None:
    """Map an absolute path under the feat worktree to a /media/feat/... URL."""
    if not abs_path:
        return None
    try:
        rel = Path(abs_path).resolve().relative_to(REPO.resolve())
        return f"/media/feat/{rel.as_posix()}"
    except (ValueError, OSError):
        return None


def save_enrich(batch_id: str, *, items: list[dict], now: datetime | None = None) -> Path:
    """Stage 3 — per-item enrichment detail (screenshot, media, AI draft) for one run.

    items: [{title, url, fmt, screenshot, media_path, draft, warnings}]
    Stored keyed by batch_id so the Enrich page can show what each post became.
    """
    now, date, _st, hms = _stamp(now)
    ENRICH_DIR.mkdir(parents=True, exist_ok=True)
    path = ENRICH_DIR / f"{batch_id}.json"
    out_items = []
    for it in items:
        draft = it.get("draft") or {}
        out_items.append({
            "title": it.get("title", ""),
            "url": it.get("url", ""),
            "fmt": it.get("fmt", ""),
            "screenshot_url": _media_url(it.get("screenshot")),
            "media_url": _media_url(it.get("media_path")),
            "media_type": it.get("media_type"),
            "draft": {
                "hook": draft.get("hook", ""),
                "headline": draft.get("headline", ""),
                "category": draft.get("category", ""),
                "body_bullets": draft.get("body_bullets", []) or draft.get("body", []),
                "commentary": draft.get("commentary", ""),
            },
            "warnings": it.get("warnings", []),
        })
    payload = {"batch_id": batch_id, "ran_at": now.isoformat(), "date": date,
               "time": hms, "count": len(out_items), "items": out_items}
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def save_batch(batch_id: str, *, subreddits: list[str], source: str,
               members: list[dict], now: datetime | None = None) -> Path:
    """Record which produced post dirs belong to one pipeline run (a 'batch'),
    so the gallery can filter outputs by batch. members: [{dir,title,fmt}]."""
    now, date, _st, hms = _stamp(now)
    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    path = BATCH_DIR / f"{batch_id}.json"
    payload = {
        "batch_id": batch_id, "ran_at": now.isoformat(), "date": date, "time": hms,
        "source": source, "subreddits": subreddits,
        "count": len(members),
        # store dirs relative to repo root so the server can match indexed outputs
        "members": [{"dir": m["dir"], "title": m.get("title", ""),
                     "fmt": m.get("fmt", "")} for m in members],
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def save_discovery(pool: list[dict], *, subreddits: list[str], source: str = "discovery",
                   now: datetime | None = None, scraped_total: int | None = None,
                   rejected: list[dict] | None = None) -> Path:
    """Stage 1b — the FILTERED + RANKED pool (survivors), plus optional rejects."""
    now, date, stamp, hms = _stamp(now)
    day = DISCOVERY_DIR / date
    day.mkdir(parents=True, exist_ok=True)
    path = day / f"{stamp}.json"
    cands = [_slim(c, _RANK_KEEP) for c in pool]
    rej = [_slim(c, _RANK_KEEP) for c in (rejected or [])]
    videos = sum(1 for c in cands if c.get("media_type") == "video")
    images = sum(1 for c in cands if c.get("media_type") == "image")
    payload = {
        "ran_at": now.isoformat(), "date": date, "time": hms, "source": source,
        "stage": "discovery", "subreddits": subreddits,
        "scraped_total": scraped_total, "total": len(cands), "rejected_total": len(rej),
        "media_summary": {"image": images, "video": videos,
                          "other": len(cands) - images - videos},
        "candidates": cands, "rejected": rej,
    }
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return path

#!/usr/bin/env python3
"""run_scrape_rank.py — Layer 1 split into two explicit, separately-saved stages:

    Stage 1a  SCRAPE        read_reddit + dedup           -> output/scrape/<date>/<t>.json
    Stage 1b  FILTER+RANK   LLM niche-relevance + sort    -> output/discovery/<date>/<t>.json

Emits @@STAGE markers so the dashboard can track each stage. Run standalone, or
let the dashboard call it. The two stages can also be run independently with
--only scrape | --only rank (rank reads the newest saved scrape).

Usage:
    .venv/bin/python scripts/run_scrape_rank.py --subreddits r/LocalLLaMA,r/ClaudeAI
    .venv/bin/python scripts/run_scrape_rank.py --only scrape
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.pipeline import relevance as _relevance
from scripts.pipeline import sources as _sources
from scripts.pipeline.discovery_log import (SCRAPE_DIR, save_discovery, save_scrape)

DEFAULT_SUBS = ["r/LocalLLaMA", "r/ClaudeAI", "r/singularity"]


def marker(**kw):
    print("@@STAGE " + json.dumps(kw, separators=(",", ":")), flush=True)


def _report(stage, message, pct=None):
    print(f"    [{stage}] {message}", flush=True)


def do_scrape(subs: list[str]) -> list[dict]:
    marker(stage="scrape", status="start", subreddits=subs)
    print(f"  Scraping: {', '.join(subs)}", flush=True)
    raw = _sources.read_reddit([s.replace("r/", "") for s in subs], _report)
    pool = _sources._merge_dedup_sort(raw)
    saved = save_scrape(pool, subreddits=subs, source="run_scrape_rank")
    by_src: dict[str, int] = {}
    for c in pool:
        by_src[c.get("source_handle", "?")] = by_src.get(c.get("source_handle", "?"), 0) + 1
    marker(stage="scrape", status="done", scraped=len(raw), deduped=len(pool),
           by_source=by_src, saved=str(saved))
    print(f"  Scraped {len(raw)} -> {len(pool)} after dedup. Saved -> {saved}", flush=True)
    return pool


def do_rank(pool: list[dict], subs: list[str]) -> list[dict]:
    marker(stage="rank", status="start", n=len(pool))
    scraped_total = len(pool)
    if not pool:
        marker(stage="rank", status="done", kept=0, rejected=0, scraped=0)
        return []

    if _relevance.relevance_enabled():
        stop = threading.Event()
        hb = threading.Thread(target=_sources._heartbeat,
                              args=(_report, stop, "judging relevance…"), daemon=True)
        hb.start()
        try:
            verdicts = _relevance.judge_relevance(pool, _report)
        finally:
            stop.set(); hb.join(timeout=5)
        # survivors (annotated + sorted)
        survivors = _sources._apply_relevance(list(pool), verdicts)
        survivor_urls = {c.get("url") for c in survivors}
        # rejected = scraped minus survivors, annotated with their verdict
        rejected = []
        for i, c in enumerate(pool):
            if c.get("url") in survivor_urls:
                continue
            v = verdicts.get(f"c{i}", {})
            c = dict(c)
            c["relevance"] = float(v.get("relevance", 0))
            c["relevance_reason"] = str(v.get("reason", ""))
            c["keep"] = False
            rejected.append(c)
    else:
        survivors = _sources._merge_dedup_sort(pool)
        rejected = []

    saved = save_discovery(survivors, subreddits=subs, source="run_scrape_rank",
                           scraped_total=scraped_total, rejected=rejected)
    marker(stage="rank", status="done", kept=len(survivors), rejected=len(rejected),
           scraped=scraped_total, saved=str(saved))
    print(f"  Ranked: kept {len(survivors)} / {scraped_total} "
          f"({len(rejected)} filtered out). Saved -> {saved}", flush=True)
    return survivors


def _load_latest_scrape() -> list[dict]:
    if not SCRAPE_DIR.exists():
        return []
    files = sorted(SCRAPE_DIR.glob("*/*.json"), reverse=True)
    if not files:
        return []
    return json.loads(files[0].read_text(encoding="utf-8")).get("candidates", [])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--subreddits", default=None, help="Comma-separated subreddit list")
    ap.add_argument("--only", choices=["scrape", "rank"], default=None)
    args = ap.parse_args()
    subs = ([s.strip() for s in args.subreddits.split(",") if s.strip()]
            if args.subreddits else DEFAULT_SUBS)

    try:
        if args.only == "scrape":
            do_scrape(subs)
        elif args.only == "rank":
            pool = _load_latest_scrape()
            if not pool:
                marker(stage="rank", status="error", error="no saved scrape to rank")
                return 1
            do_rank(pool, subs)
        else:
            pool = do_scrape(subs)
            do_rank(pool, subs)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        marker(stage="error", status="error", error=str(e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

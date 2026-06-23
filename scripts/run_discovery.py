#!/usr/bin/env python3
"""Headless discovery driver — runs the live pipeline discover() (now with the
LLM niche-relevance judge) and prints the ranked candidate pool, flagging which
posts need manual media download.

Usage:
    .venv/bin/python scripts/run_discovery.py r/LocalLLaMA r/singularity ...
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.pipeline.sources import discover


def _report(stage: str, message: str, pct=None) -> None:
    print(f"  [{stage}] {message}", file=sys.stderr)


def main() -> int:
    subs = sys.argv[1:] or ["r/LocalLLaMA", "r/singularity", "r/ClaudeAI"]
    print(f"Discovering across: {', '.join(subs)}", file=sys.stderr)
    pool = discover({"reddit_subs": subs, "rss_feeds": False, "pasted_url": None}, _report)

    print(f"\n{'='*78}")
    print(f"RANKED CANDIDATES — {len(pool)} kept after niche-relevance filter")
    print(f"{'='*78}\n")

    for i, c in enumerate(pool, 1):
        rel = c.get("relevance")
        fs = c.get("final_score")
        rel_str = f"rel={rel:.1f}" if rel is not None else "rel=—"
        fs_str = f"score={fs:.1f}" if fs is not None else "score=—"
        media = c.get("media_type", "none")
        # Does this candidate need manual media download?
        needs_dl = media in ("video",) or (media == "image" and not c.get("media_url"))
        flag = "  ⚠ NEEDS MEDIA DOWNLOAD" if media == "video" else ""
        print(f"{i:2}. [{rel_str} {fs_str}] [{media:5}] {(c.get('title') or '')[:64]}")
        print(f"      {c.get('source_handle','')}  ·  {c.get('url','')}")
        if c.get("relevance_reason"):
            print(f"      why: {c['relevance_reason']}")
        if media == "video":
            print(f"      ⚠ VIDEO — download manually (yt-dlp / rapidsave), then feed to make_grouped_carousel.py")
        print()

    # Summary of what needs downloading
    videos = [c for c in pool if c.get("media_type") == "video"]
    images = [c for c in pool if c.get("media_type") == "image"]
    print(f"{'='*78}")
    print(f"MEDIA SUMMARY: {len(images)} image posts (auto), {len(videos)} video posts (MANUAL download)")
    print(f"{'='*78}")

    # Persist this run so the dashboard can browse it by date.
    from scripts.pipeline.discovery_log import save_discovery
    saved = save_discovery(pool, subreddits=subs, source="run_discovery")
    print(f"\nSaved discovery run -> {saved}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

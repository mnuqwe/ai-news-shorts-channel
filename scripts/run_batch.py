#!/usr/bin/env python3
"""Headless batch runner — discover top-N AI news, then produce a balanced mix
of 9:16 narrated videos and 1:1 image carousels.

This is the non-interactive sibling of the Autopilot TUI. It runs the same
engine (discover → enrich → produce) end-to-end without keyboard input, and
deliberately alternates the output FORMAT across the ranked pool so a single
run yields both video shorts and image carousels.

Format balancing
----------------
Reddit AI-news posts are usually text/link posts (media_type "none"); enrich()
captures a page screenshot for each, which feeds EITHER path. So "balance" here
means the rendered format, not the source media:

  * video    -> diy-style  (make_video.py): Kokoro TTS + captions, renders
                 without music if the music library is empty.
  * carousel -> carousel-static (make_carousel.py): frozen 1:1 cover image.

Items are assigned round-robin starting with carousel (fast first result):
carousel, video, carousel, video, ... Override the ratio with --ratio.

Usage:
    .venv/bin/python scripts/run_batch.py --top 5
    .venv/bin/python scripts/run_batch.py --top 5 --subreddits r/LocalLLaMA,r/singularity
    .venv/bin/python scripts/run_batch.py --top 5 --order video,carousel,video,carousel,carousel
"""
from __future__ import annotations

import argparse
import sys
import traceback
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.pipeline import engine
from scripts.pipeline.registry import load_templates

DEFAULT_SUBREDDITS = [
    "r/LocalLLaMA",
    "r/MachineLearning",
    "r/artificial",
    "r/singularity",
    "r/StableDiffusion",
]

# Format -> template name. Both templates work from the page screenshot that
# enrich() captures, so a text-only post can render either way.
FORMAT_TEMPLATE = {
    "video": "diy-style",
    "carousel": "carousel-static",
}


def _report(stage: str, message: str, pct=None) -> None:
    print(f"    [{stage}] {message}", file=sys.stderr)


def _balanced_order(n: int, override: str | None) -> list[str]:
    """Return a list of n format names. Round-robin carousel/video unless the
    caller passed an explicit comma-separated --order."""
    if override:
        seq = [s.strip() for s in override.split(",") if s.strip()]
        if any(s not in FORMAT_TEMPLATE for s in seq):
            raise SystemExit(f"--order values must be one of {list(FORMAT_TEMPLATE)}")
        # cycle the given pattern out to n
        return [seq[i % len(seq)] for i in range(n)]
    # default: alternate starting with carousel (quick first win)
    cycle = ["carousel", "video"]
    return [cycle[i % 2] for i in range(n)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--top", type=int, default=5, help="How many top posts to produce (default 5)")
    ap.add_argument("--subreddits", default=None,
                    help="Comma-separated subreddit list (default: AI subs)")
    ap.add_argument("--ratio", default="square",
                    help="Carousel ratio: square|portrait|vertical (videos are always vertical)")
    ap.add_argument("--order", default=None,
                    help="Explicit comma-separated format pattern, e.g. video,carousel")
    args = ap.parse_args()

    subs = ([s.strip() for s in args.subreddits.split(",") if s.strip()]
            if args.subreddits else DEFAULT_SUBREDDITS)

    templates = load_templates(Path(engine.TEMPLATES_DIR))
    by_name = {t.name: t for t in templates}
    for fmt, name in FORMAT_TEMPLATE.items():
        if name not in by_name:
            print(f"template {name!r} for format {fmt!r} not found", file=sys.stderr)
            return 2

    print(f"\n  Batch — discovering across: {', '.join(subs)}", file=sys.stderr)
    pool = engine.discover(
        {"reddit_subs": [s.replace("r/", "") for s in subs],
         "rss_feeds": False, "pasted_url": None},
        _report,
    )
    if not pool:
        print("\n  No candidates found. Exiting.", file=sys.stderr)
        return 1

    chosen = pool[: args.top]
    plan = _balanced_order(len(chosen), args.order)
    print(f"\n  Discovered {len(pool)} candidates; producing top {len(chosen)}:", file=sys.stderr)
    for i, (cand, fmt) in enumerate(zip(chosen, plan), 1):
        print(f"   {i}. [{fmt:8}] {(cand.get('title') or '')[:64]}", file=sys.stderr)

    results = []
    for i, (cand, fmt) in enumerate(zip(chosen, plan), 1):
        title = (cand.get("title") or "")[:60]
        print(f"\n=== [{i}/{len(chosen)}] [{fmt}] {title} ===", file=sys.stderr)
        tmpl = by_name[FORMAT_TEMPLATE[fmt]]
        engine_fmt = "carousel" if fmt == "carousel" else "video"
        try:
            if fmt == "carousel":
                cand["ratio"] = args.ratio
            engine.enrich(cand, engine_fmt, _report)
            has_media = bool(cand.get("media_path")) or bool(cand.get("screenshot"))
            if not has_media:
                results.append((title, fmt, None, "no media/screenshot"))
                continue
            out_dir = engine.produce(cand, tmpl, engine_fmt, _report)
            produced = None
            for name in ("final.mp4", "cover.mp4", "cover.png"):
                p = Path(out_dir) / name
                if p.exists():
                    produced = p
                    break
            results.append((title, fmt, str(produced or out_dir), "ok"))
        except Exception as e:  # noqa: BLE001
            print(f"  FAILED: {e}", file=sys.stderr)
            traceback.print_exc()
            results.append((title, fmt, None, f"error: {e}"))

    print(f"\n{'='*78}")
    print("BATCH RESULTS")
    print(f"{'='*78}")
    n_ok = sum(1 for *_, note in results if note == "ok")
    for title, fmt, out, note in results:
        status = "OK  " if out and note == "ok" else "FAIL"
        print(f"[{status}] [{fmt:8}] {title}")
        if out:
            print(f"          → {out}")
        if note != "ok":
            print(f"          ! {note}")
    print(f"\n  {n_ok}/{len(results)} produced.")
    return 0 if n_ok else 1


if __name__ == "__main__":
    sys.exit(main())

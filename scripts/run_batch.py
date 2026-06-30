#!/usr/bin/env python3
"""run_batch.py — DEPRECATED thin shim.

The grouped-carousel pipeline that used to live here has been merged into the
single unified entry point, scripts/run_pipeline.py. run_batch.py now just
translates its old flags into `run_pipeline.py --formats grouped …` and execs
it, so existing cron jobs, docs, and muscle-memory keep working while there is
exactly ONE real implementation.

Equivalent commands:
    OLD: .venv/bin/python scripts/run_batch.py --top 5 --theme "best AI tools"
    NEW: .venv/bin/python scripts/run_pipeline.py --formats grouped --top 5 --theme "best AI tools"

Every flag run_batch accepted (--top, --title, --subreddits, --theme, --rss,
--no-reddit, --ratio, --output, -v) is accepted by run_pipeline unchanged.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RUN_PIPELINE = REPO / "scripts" / "run_pipeline.py"


def main() -> int:
    ap = argparse.ArgumentParser(
        description="DEPRECATED shim for `run_pipeline.py --formats grouped`.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--title", default=None)
    ap.add_argument("--subreddits", default=None)
    ap.add_argument("--theme", default=None)
    ap.add_argument("--rss", action="store_true")
    ap.add_argument("--no-reddit", action="store_true")
    ap.add_argument("--ratio", default="portrait")
    ap.add_argument("--output", type=Path, default=None)
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    argv = [sys.executable, str(RUN_PIPELINE), "--formats", "grouped",
            "--top", str(args.top), "--ratio", args.ratio]
    if args.subreddits:
        argv += ["--subreddits", args.subreddits]
    if args.theme:
        argv += ["--theme", args.theme]
    if args.title:
        argv += ["--title", args.title]
    if args.output:
        argv += ["--output", str(args.output)]
    if args.rss:
        argv.append("--rss")
    if args.no_reddit:
        argv.append("--no-reddit")
    if args.verbose:
        argv.append("--verbose")

    print("run_batch.py is now a shim for `run_pipeline.py --formats grouped`.",
          file=sys.stderr)
    print(f"  → {' '.join(argv)}", file=sys.stderr)
    os.execv(sys.executable, argv)
    return 0  # unreachable (execv replaces the process)


if __name__ == "__main__":
    sys.exit(main())

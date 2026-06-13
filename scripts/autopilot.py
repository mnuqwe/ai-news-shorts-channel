#!/usr/bin/env python3
"""
autopilot.py — Thin entry point for the Autopilot content pipeline.

Default (no flags):    Launch the Textual TUI (AutopilotApp).
--no-tui:             Run a headless sequential flow using the engine directly.
--post-url <url>:     Fast path — skip discovery, use a single Reddit post URL.
--subreddits <list>:  Comma-separated subreddit names (with or without r/ prefix).
--rss:                Also read latest data/raw/*.jsonl RSS candidates.
--limit <n>:          Max posts to fetch per subreddit (default: 8).
-v / --verbose:       Verbose logging.

Usage:
    .venv/bin/python scripts/autopilot.py
    .venv/bin/python scripts/autopilot.py --no-tui
    .venv/bin/python scripts/autopilot.py --post-url "https://reddit.com/r/..."
    .venv/bin/python scripts/autopilot.py --subreddits "r/LocalLLaMA,MachineLearning"
    .venv/bin/python scripts/autopilot.py --no-tui --rss --limit 5
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

# Repo root on sys.path so `scripts.*` imports resolve from here, matching the
# import scheme used by the rest of the pipeline (tests/conftest.py also adds it).
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

log = logging.getLogger("autopilot")

# ---------------------------------------------------------------------------
# Default subreddit list (AI-focused) — mirrors the old autopilot defaults
# ---------------------------------------------------------------------------
DEFAULT_SUBREDDITS: list[str] = [
    "LocalLLaMA",
    "MachineLearning",
    "artificial",
    "singularity",
    "StableDiffusion",
]


# ---------------------------------------------------------------------------
# Helper: strip the leading "r/" prefix from a subreddit name
# ---------------------------------------------------------------------------

def _strip_sub_prefix(s: str) -> str:
    """Return *s* with a leading ``r/`` prefix removed, or *s* unchanged.

    Uses an explicit startswith check (NOT str.lstrip("r/")) because
    ``"r/rust".lstrip("r/")`` produces ``"ust"`` — lstrip removes characters,
    not a prefix string.  This helper is safe for any subreddit name.
    """
    return s[2:] if s.startswith("r/") else s


# ---------------------------------------------------------------------------
# F.2 — build_parser
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    """Return the ArgumentParser for autopilot.py (used by tests and main())."""
    p = argparse.ArgumentParser(
        prog="autopilot",
        description="Autopilot: discover → review → enrich → produce",
    )
    p.add_argument(
        "--no-tui",
        action="store_true",
        default=False,
        help="Run headless (no Textual UI); stream progress to stdout.",
    )
    p.add_argument(
        "--subreddits",
        type=str,
        default=None,
        help="Comma-separated subreddit list, with or without r/ prefix "
             "(default: AI-related subs).",
    )
    p.add_argument(
        "--limit",
        type=int,
        default=8,
        help="Max posts to fetch per subreddit (default: 8).",
    )
    p.add_argument(
        "--post-url",
        type=str,
        default=None,
        dest="post_url",
        help="Directly use this Reddit post URL (skip subreddit discovery).",
    )
    p.add_argument(
        "--rss",
        action="store_true",
        default=False,
        help="Include latest data/raw/*.jsonl RSS candidates.",
    )
    p.add_argument(
        "-v", "--verbose",
        action="store_true",
        default=False,
        help="Verbose logging.",
    )
    return p


# ---------------------------------------------------------------------------
# F.3 — build_sources
# ---------------------------------------------------------------------------

def build_sources(args: argparse.Namespace) -> dict:
    """Build the ``sources`` dict expected by ``engine.discover()`` from parsed args.

    When ``--post-url`` is given, reddit scraping is skipped (``reddit_subs=[]``)
    and the URL is placed in ``pasted_url``.  Otherwise the subreddit list is
    built from ``--subreddits`` (comma-split, r/ prefix stripped) or the
    ``DEFAULT_SUBREDDITS`` constant.

    ``rss_feeds`` is True only when ``--rss`` is explicitly passed.

    Returned dict shape (matches ``sources.discover()`` contract):
        {
          "reddit_subs": list[str],   # bare names, no r/ prefix
          "rss_feeds":   bool,
          "pasted_url":  str | None,
        }
    """
    pasted_url: str | None = args.post_url or None

    if pasted_url:
        # Fast path: single URL — skip all subreddit scraping
        reddit_subs: list[str] = []
    elif args.subreddits:
        reddit_subs = [
            _strip_sub_prefix(s.strip())
            for s in args.subreddits.split(",")
            if s.strip()
        ]
    else:
        reddit_subs = list(DEFAULT_SUBREDDITS)

    return {
        "reddit_subs": reddit_subs,
        "rss_feeds": bool(args.rss),
        "pasted_url": pasted_url,
    }


# ---------------------------------------------------------------------------
# F.4 — TUI launch path
# ---------------------------------------------------------------------------

def _launch_tui(args: argparse.Namespace) -> None:
    """Start the Textual application (the default path)."""
    from scripts.tui.app import AutopilotApp  # deferred so --no-tui avoids Textual

    AutopilotApp(initial_args=args).run()


# ---------------------------------------------------------------------------
# F.5 — headless flow (--no-tui)
# ---------------------------------------------------------------------------

def _run_headless(args: argparse.Namespace) -> None:
    """Sequential headless pipeline: discover → print candidates → exit.

    The headless mode intentionally mirrors what the TUI batch worker does
    (engine.discover + engine.enrich + engine.produce) but streams progress
    lines to stdout via ``report=print``-compatible lambda.  Actual enrich /
    produce are only triggered when a ``--post-url`` is given (single-item
    fast path); without it, the discovered pool is printed for review so the
    operator can restart with the TUI.
    """
    from scripts.pipeline import engine

    report = lambda stage, message, pct=None: print(  # noqa: E731
        f"[{stage}] {message}" + (f" ({pct:.0%})" if pct is not None else "")
    )

    sources = build_sources(args)
    print("\n  Autopilot — headless mode")
    print(f"  sources: {sources}\n")

    candidates = engine.discover(sources, report)

    if not candidates:
        print("\n  No candidates found. Exiting.")
        return

    print(f"\n  Found {len(candidates)} candidate(s).")
    for i, c in enumerate(candidates[:15], 1):
        title = c.get("title", "(no title)")[:70]
        score = c.get("score", 0)
        print(f"  {i:>2}. [{score:>5}] {title}")

    if args.post_url:
        # Single-item fast path: enrich + produce the fetched candidate.
        # The TUI normally owns format/template selection; headless defaults to
        # carousel + the first available template.
        from pathlib import Path
        from scripts.pipeline.registry import load_templates

        templates = load_templates(Path(engine.TEMPLATES_DIR))
        if not templates:
            print("\n  No templates found — cannot produce. Exiting.")
            return

        candidate = candidates[0]
        fmt = "carousel"
        template = next(
            (t for t in templates if t.kind == "carousel"),
            templates[0],
        )

        print(f"\n  Enriching: {candidate.get('title', '')[:60]}")
        engine.enrich(candidate, fmt, report)

        from scripts.pipeline.state import ItemState
        item = ItemState(
            candidate=candidate,
            format=fmt,
            template=template.name,
        )

        print(f"\n  Producing with template: {template.name}")
        out = engine.produce(item, template, fmt, report)
        print(f"\n  Done! Output at: {out}")
    else:
        print("\n  (Use --post-url to run the full enrich+produce pipeline headlessly,")
        print("   or run without --no-tui to launch the interactive TUI.)")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s: %(message)s",
    )

    if args.no_tui:
        _run_headless(args)
    else:
        _launch_tui(args)


if __name__ == "__main__":
    main()

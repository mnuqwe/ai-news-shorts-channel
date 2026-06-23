#!/usr/bin/env python3
"""rerender.py — re-render a single already-produced post from its saved
enriched.json, reusing whatever assets currently sit in its output dir.

Used by the dashboard's "replace asset → re-render" flow: the UI overwrites
screenshot.png / media/<file> with a higher-quality upload, then calls this to
rebuild final.mp4 / cover.png WITHOUT re-scraping or re-drafting (fast, free).

Usage:
    .venv/bin/python scripts/rerender.py --dir output/autopilot/<id> [--format reel|carousel|grouped]

If --format is omitted it re-uses the format recorded in metadata.json (else carousel).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.pipeline import engine
from scripts.pipeline.registry import load_templates

FORMAT_TEMPLATE = {"reel": "diy-style", "carousel": "carousel-static"}


def _report(stage: str, message: str, pct=None) -> None:
    print(f"  [{stage}] {message}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="produced post dir (contains enriched.json)")
    ap.add_argument("--format", default=None, choices=["reel", "carousel", "grouped"])
    args = ap.parse_args()

    out_dir = (REPO / args.dir) if not Path(args.dir).is_absolute() else Path(args.dir)
    enriched_f = out_dir / "enriched.json"
    if not enriched_f.exists():
        print(f"ERROR: no enriched.json in {out_dir} — cannot re-render", file=sys.stderr)
        return 2

    cand = json.loads(enriched_f.read_text(encoding="utf-8"))

    # decide format
    fmt = args.format
    if not fmt:
        meta = out_dir / "metadata.json"
        if meta.exists():
            try:
                fmt = (json.loads(meta.read_text()).get("template") or "")
                fmt = "reel" if "video" in fmt or "diy" in fmt or "reel" in fmt else "carousel"
            except Exception:
                fmt = "carousel"
        else:
            fmt = "carousel"

    print(f"Re-rendering {out_dir.name} as {fmt} (reusing current assets)…", flush=True)

    if fmt == "grouped":
        engine.produce_group(title="Top AI News", members=[cand], out_dir=out_dir,
                             ratio=cand.get("ratio") or "square", report=_report)
    else:
        templates = load_templates(Path(engine.TEMPLATES_DIR))
        by_name = {t.name: t for t in templates}
        tmpl = by_name[FORMAT_TEMPLATE[fmt]]
        engine_fmt = "video" if fmt == "reel" else "carousel"
        if fmt == "carousel":
            cand["ratio"] = cand.get("ratio") or "square"
        engine.produce(cand, tmpl, engine_fmt, _report)

    print(f"DONE: re-rendered {out_dir}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
